"""Headless libretro host that runs several GBA cores linked by their
netpacket interface, in lockstep, inside one process.

Each instance loads its own copy of the core library, so every emulated GBA
has its own globals. Packets a core sends are queued for the destination
instance and delivered when that core polls for packets or before its next
frame. Runs are repeatable, except for what the core takes from the host:
the adapter's random device ids and, for games with one, the cartridge clock.
"""

import _ctypes
import ctypes
import os
import shutil
import struct
import tempfile
import zlib

RIG_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_PATH = os.path.join(RIG_DIR, "third_party", "gpsp", "gpsp_libretro.dylib")
# Built-in BIOS (no BIOS file needed) and the Wireless Adapter on the serial port.
CORE_OPTIONS = {"gpsp_bios": "builtin", "gpsp_serial": "rfu"}

# libretro constants (libretro.h)
ENV_SET_PIXEL_FORMAT = 10
ENV_GET_VARIABLE = 15
ENV_SET_VARIABLES = 16
ENV_GET_INPUT_BITMASKS = 51 | 0x10000
ENV_SET_NETPACKET_INTERFACE = 78
DEVICE_ID_JOYPAD_MASK = 256
MEMORY_SAVE_RAM = 0
NETPACKET_BROADCAST = 0xFFFF
PIXEL_FORMAT_RGB565 = 2

# GBA buttons by libretro joypad id
BUTTONS = {
    "B": 0, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5,
    "LEFT": 6, "RIGHT": 7, "A": 8, "L": 10, "R": 11,
}

ENV_CB = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
VIDEO_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
AUDIO_SAMPLE_CB = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
AUDIO_BATCH_CB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
INPUT_POLL_CB = ctypes.CFUNCTYPE(None)
INPUT_STATE_CB = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

NP_SEND = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint16)
NP_POLL_RECEIVE = ctypes.CFUNCTYPE(None)
NP_START = ctypes.CFUNCTYPE(None, ctypes.c_uint16, NP_SEND, NP_POLL_RECEIVE)
NP_RECEIVE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint16)
NP_STOP = ctypes.CFUNCTYPE(None)
NP_POLL = ctypes.CFUNCTYPE(None)
NP_CONNECTED = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint16)
NP_DISCONNECTED = ctypes.CFUNCTYPE(None, ctypes.c_uint16)


class RetroVariable(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroSystemAvInfo(ctypes.Structure):
    _fields_ = [("base_width", ctypes.c_uint), ("base_height", ctypes.c_uint),
                ("max_width", ctypes.c_uint), ("max_height", ctypes.c_uint),
                ("aspect_ratio", ctypes.c_float), ("fps", ctypes.c_double),
                ("sample_rate", ctypes.c_double)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p),
                ("size", ctypes.c_size_t), ("meta", ctypes.c_char_p)]


class NetpacketCallback(ctypes.Structure):
    _fields_ = [("start", NP_START), ("receive", NP_RECEIVE), ("stop", NP_STOP),
                ("poll", NP_POLL), ("connected", NP_CONNECTED),
                ("disconnected", NP_DISCONNECTED), ("protocol_version", ctypes.c_char_p)]


class Core:
    """One emulated GBA: a private copy of the core library with a ROM loaded."""

    def __init__(self, rom_path, core_path=CORE_PATH, options=CORE_OPTIONS):
        # The loader shares one image per file, so load a private copy. The
        # mapping outlives the file, which is removed straight away.
        tmpdir = tempfile.mkdtemp(prefix="linkrig-")
        try:
            lib_copy = os.path.join(tmpdir, os.path.basename(core_path))
            shutil.copyfile(core_path, lib_copy)
            self.lib = ctypes.CDLL(lib_copy, mode=os.RTLD_LOCAL)
        finally:
            shutil.rmtree(tmpdir)
        self.options = {k.encode(): v.encode() for k, v in options.items()}
        self.option_values = {}
        self.netpacket = None
        self.buttons = 0
        self.frame = None
        self.inbox = []
        self.link = None
        self.client_id = None
        # Set to a bytearray to collect the sound (interleaved 16-bit stereo).
        self.audio = None

        # Keep every ctypes callback referenced for the life of the core.
        self._callbacks = [
            ENV_CB(self._environment), VIDEO_CB(self._video),
            AUDIO_SAMPLE_CB(self._audio_sample),
            AUDIO_BATCH_CB(self._audio_batch),
            INPUT_POLL_CB(lambda: None), INPUT_STATE_CB(self._input_state),
            NP_SEND(self._np_send), NP_POLL_RECEIVE(self._np_poll_receive),
        ]
        env, video, sample, batch, poll, state, self._send_fn, self._poll_fn = self._callbacks
        lib = self.lib
        lib.retro_set_environment(env)
        lib.retro_set_video_refresh(video)
        lib.retro_set_audio_sample(sample)
        lib.retro_set_audio_sample_batch(batch)
        lib.retro_set_input_poll(poll)
        lib.retro_set_input_state(state)
        lib.retro_init()

        lib.retro_get_memory_data.restype = ctypes.c_void_p
        lib.retro_get_memory_size.restype = ctypes.c_size_t
        self._rom_path = os.path.abspath(rom_path).encode()
        info = RetroGameInfo(self._rom_path, None, 0, None)
        if not lib.retro_load_game(ctypes.byref(info)):
            raise RuntimeError(f"core could not load {rom_path}")

    def _environment(self, cmd, data):
        if cmd == ENV_GET_VARIABLE:
            var = RetroVariable.from_address(data)
            value = self.options.get(var.key)
            if value is None:
                return False
            # The core keeps the pointer, so keep the buffer alive.
            buf = self.option_values.setdefault(var.key, ctypes.create_string_buffer(value))
            var.value = ctypes.cast(buf, ctypes.c_char_p)
            return True
        if cmd == ENV_SET_PIXEL_FORMAT:
            return ctypes.c_int.from_address(data).value == PIXEL_FORMAT_RGB565
        if cmd in (ENV_GET_INPUT_BITMASKS, ENV_SET_VARIABLES):
            return True
        if cmd == ENV_SET_NETPACKET_INTERFACE:
            self.netpacket = NetpacketCallback.from_buffer_copy(NetpacketCallback.from_address(data))
            return True
        return False

    def _video(self, data, width, height, pitch):
        if data:
            self.frame = (ctypes.string_at(data, pitch * height), width, height, pitch)

    def _audio_sample(self, left, right):
        if self.audio is not None:
            self.audio += struct.pack("<hh", left, right)

    def _audio_batch(self, data, frames):
        if self.audio is not None:
            self.audio += ctypes.string_at(data, frames * 4)
        return frames

    def av_info(self):
        """(frames per second, sound sample rate) the core runs at."""
        info = RetroSystemAvInfo()
        self.lib.retro_get_system_av_info(ctypes.byref(info))
        return info.fps, info.sample_rate

    def _input_state(self, port, device, index, button):
        if port != 0:
            return 0
        if button == DEVICE_ID_JOYPAD_MASK:
            return self.buttons
        return (self.buttons >> button) & 1

    def _np_send(self, flags, buf, length, dest):
        self.link.send(self, ctypes.string_at(buf, length), dest)

    def _np_poll_receive(self):
        inbox, self.inbox = self.inbox, []
        for payload, source in inbox:
            self.netpacket.receive(payload, len(payload), source)

    def start_netpacket(self, client_id):
        self.client_id = client_id
        self.netpacket.start(client_id, self._send_fn, self._poll_fn)

    def run_frame(self, buttons):
        self.buttons = buttons
        self._np_poll_receive()
        self.lib.retro_run()

    def _save_ram(self):
        size = self.lib.retro_get_memory_size(MEMORY_SAVE_RAM)
        return self.lib.retro_get_memory_data(MEMORY_SAVE_RAM), size

    def load_save(self, path):
        ptr, size = self._save_ram()
        with open(path, "rb") as f:
            data = f.read()
        if len(data) > size:
            raise ValueError(f"{path} is larger than the core's save memory ({size} bytes)")
        ctypes.memmove(ptr, data, len(data))

    def read_save(self, size):
        ptr, core_size = self._save_ram()
        return ctypes.string_at(ptr, min(size, core_size))

    def write_png(self, path):
        data, width, height, pitch = self.frame
        rows = bytearray()
        for y in range(height):
            rows.append(0)
            for (pixel,) in struct.iter_unpack("<H", data[y * pitch:y * pitch + width * 2]):
                r, g, b = pixel >> 11, (pixel >> 5) & 0x3F, pixel & 0x1F
                rows += bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))

        def chunk(tag, body):
            return (struct.pack(">I", len(body)) + tag + body
                    + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
            f.write(chunk(b"IDAT", zlib.compress(bytes(rows), 9)))
            f.write(chunk(b"IEND", b""))

    def close(self):
        if self.lib is None:
            return
        self.lib.retro_unload_game()
        self.lib.retro_deinit()
        # Each core is a private copy of the library: unload it, or every core
        # a long run makes keeps its memory until the process ends.
        _ctypes.dlclose(self.lib._handle)
        self.lib = None


class Link:
    """A netpacket session: instance 0 is the session host, the others clients."""

    def __init__(self, cores):
        self.cores = cores
        self.packets = [0] * len(cores)  # packets sent, by instance
        for client_id, core in enumerate(cores):
            if core.netpacket is None:
                raise RuntimeError("the core has no netpacket interface")
            core.link = self
            core.start_netpacket(client_id)
        host = cores[0]
        for core in cores[1:]:
            if not host.netpacket.connected(core.client_id):
                raise RuntimeError("the host core refused a client")

    def send(self, sender, payload, dest):
        self.packets[sender.client_id] += 1
        for core in self.cores:
            if core is not sender and dest in (NETPACKET_BROADCAST, core.client_id):
                core.inbox.append((payload, sender.client_id))


class InputScript:
    """Button input for one instance, read from a text file.

    One command per line, '#' starts a comment:
      wait N             release all buttons for N frames
      press BUTTONS [K]  tap K times (default once): hold 4 frames, release 56
      hold BUTTONS N     hold for N frames
      shot NAME          write the current frame to NAME.png in the output directory
    BUTTONS is one button or several joined by '+', e.g. A, START, B+UP.
    shot_prefix goes in front of every screenshot name, so that two instances
    with scripts of their own can share an output directory.
    """

    PRESS_HOLD = 4
    PRESS_RELEASE = 56

    def __init__(self, path, shot_prefix=""):
        self.shot_prefix = shot_prefix
        self.steps = []  # (frames, buttons) or ("shot", name)
        with open(path) as f:
            for lineno, line in enumerate(f, 1):
                words = line.split("#", 1)[0].split()
                if not words:
                    continue
                try:
                    self._parse(words)
                except (KeyError, ValueError, IndexError):
                    raise ValueError(f"{path}:{lineno}: cannot parse '{line.strip()}'") from None

    @staticmethod
    def _mask(names):
        mask = 0
        for name in names.split("+"):
            mask |= 1 << BUTTONS[name.upper()]
        return mask

    def _parse(self, words):
        cmd, args = words[0], words[1:]
        if cmd == "wait" and len(args) == 1:
            self.steps.append((int(args[0]), 0))
        elif cmd == "press" and len(args) in (1, 2):
            for _ in range(int(args[1]) if len(args) == 2 else 1):
                self.steps.append((self.PRESS_HOLD, self._mask(args[0])))
                self.steps.append((self.PRESS_RELEASE, 0))
        elif cmd == "hold" and len(args) == 2:
            self.steps.append((int(args[1]), self._mask(args[0])))
        elif cmd == "shot" and len(args) == 1:
            self.steps.append(("shot", self.shot_prefix + args[0]))
        else:
            raise ValueError

    def timeline(self):
        """Return a list with, for each frame, (screenshots to take before it, buttons),
        followed by one (screenshots, None) entry for the shots after the last frame."""
        frames, shots = [], []
        for step in self.steps:
            if step[0] == "shot":
                shots.append(step[1])
                continue
            for _ in range(step[0]):
                frames.append((shots, step[1]))
                shots = []
        frames.append((shots, None))
        return frames


def run(cores, scripts, out_dir, on_frame=None):
    """Run the cores frame by frame in lockstep, each fed by its input script
    (no input where the script is None), until the longest script ends.
    on_frame, if given, is called after every frame all the cores ran."""
    timelines = [script.timeline() if script else [([], None)] for script in scripts]
    frames = max(len(t) for t in timelines) - 1
    for frame in range(frames + 1):
        for core, timeline in zip(cores, timelines):
            shots, buttons = timeline[frame] if frame < len(timeline) else ([], None)
            for name in shots:
                core.write_png(os.path.join(out_dir, name + ".png"))
            if frame < frames:
                core.run_frame(buttons or 0)
        if on_frame and frame < frames:
            on_frame()
