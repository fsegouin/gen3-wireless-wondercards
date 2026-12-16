// Checks the Pokemon in Generation III saves and .pk3 files with PKHeX's
// legality analysis, the one the PKHeX application shows.
//
// usage: legality.sh [--game firered|leafgreen|emerald] [--json] PATH...
//
// PATH is a save (FireRed, LeafGreen or Emerald flash), a .pk3 file (80 or
// 100 bytes), or a folder, searched for *.sav and *.pk3 files. A save's game
// is worked out from it unless --game names it; FireRed and LeafGreen saves
// cannot be told apart, so --game says which. A Japanese save is named so.
// Prints a verdict per Pokemon, or with --json one JSON document. Exits 0
// when every Pokemon is legal, 1 when one is not, 2 when an input cannot be
// read.

using System.Text.Json;
using System.Text.Json.Serialization;
using PKHeX.Core;

var game = (string?)null;
var json = false;
var paths = new List<string>();
for (var i = 0; i < args.Length; i++)
{
    switch (args[i])
    {
        case "--game" when i + 1 < args.Length:
            game = args[++i].ToLowerInvariant();
            if (game is not ("firered" or "leafgreen" or "emerald"))
                return Usage($"unknown game {args[i]}");
            break;
        case "--json":
            json = true;
            break;
        case "-h" or "--help":
            return Usage(null);
        default:
            if (args[i].StartsWith('-'))
                return Usage($"unknown option {args[i]}");
            paths.Add(args[i]);
            break;
    }
}
if (paths.Count == 0)
    return Usage(null);

var strings = GameInfo.GetStrings("en");
var files = new List<FileReport>();
var unreadable = false;
foreach (var path in paths)
{
    foreach (var file in Expand(path))
    {
        var report = Check(file, game, strings);
        unreadable |= report.Error is not null;
        files.Add(report);
    }
}
if (files.Count == 0)
{
    Console.Error.WriteLine("no .sav or .pk3 files found");
    return 2;
}

if (json)
    Console.WriteLine(JsonSerializer.Serialize(files, new JsonSerializerOptions
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    }));
else
    PrintSummary(files);

if (unreadable)
    return 2;
return files.All(f => f.Pokemon.All(p => p.Legal)) ? 0 : 1;

static int Usage(string? error)
{
    if (error is not null)
        Console.Error.WriteLine(error);
    Console.Error.WriteLine("usage: legality.sh [--game firered|leafgreen|emerald] [--json] PATH...");
    Console.Error.WriteLine("PATH: a save, a .pk3 file, or a folder holding them");
    return 2;
}

static IEnumerable<string> Expand(string path)
{
    if (!Directory.Exists(path))
        return [path];
    return Directory.EnumerateFiles(path, "*", SearchOption.AllDirectories)
        .Where(f => Path.GetExtension(f).ToLowerInvariant() is ".sav" or ".pk3")
        .Order(StringComparer.Ordinal);
}

static FileReport Check(string path, string? game, GameStrings strings)
{
    byte[] data;
    try
    {
        data = File.ReadAllBytes(path);
    }
    catch (Exception e) when (e is IOException or UnauthorizedAccessException)
    {
        return new FileReport(path, "unreadable", null, [], e.Message);
    }

    if (data.Length is 80 or 100) // a stored or a party .pk3
    {
        ParseSettings.ClearActiveTrainer();
        var pk = new PK3(data);
        return new FileReport(path, "pk3", null, [Analyse(pk, "file", null, strings)], null);
    }

    var detected = SaveUtil.TryGetSaveFile(data.ToArray(), out var found) ? found as SAV3 : null;
    if (detected is not (SAV3E or SAV3FRLG))
        return new FileReport(path, "unknown", null, [], "not a FireRed, LeafGreen or Emerald save, nor a .pk3 file");
    if (game is not null && (game == "emerald") != detected is SAV3E)
        return new FileReport(path, "save", null, [], $"--game {game}, but the save is "
                              + (detected is SAV3E ? "Emerald's" : "FireRed's or LeafGreen's"));
    var sav = game switch
    {
        "firered" => new SAV3FRLG(data) { Version = GameVersion.FR },
        "leafgreen" => new SAV3FRLG(data) { Version = GameVersion.LG },
        _ => detected,
    };
    var name = sav switch
    {
        SAV3E => "Emerald",
        SAV3FRLG when game is null => "FireRed or LeafGreen (--game says which)",
        SAV3FRLG f => f.Version == GameVersion.LG ? "LeafGreen" : "FireRed",
        _ => sav.Version.ToString(),
    };
    if (sav.Japanese) // PKHeX's reading of the save: a 5-character player name
        name = "Japanese " + name;
    ParseSettings.InitFromSaveFileData(sav);

    var pokemon = new List<PokemonReport>();
    var party = sav.PartyData;
    for (var i = 0; i < party.Count; i++)
    {
        if (party[i].Species != 0)
            pokemon.Add(Analyse(party[i], $"party {i + 1}", sav, strings, StorageSlotType.Party));
    }
    for (var box = 0; box < sav.BoxCount; box++)
    {
        for (var slot = 0; slot < sav.BoxSlotCount; slot++)
        {
            var pk = sav.GetBoxSlotAtIndex(box, slot);
            if (pk.Species != 0)
                pokemon.Add(Analyse(pk, $"box {box + 1} slot {slot + 1}", sav, strings, StorageSlotType.Box));
        }
    }
    return new FileReport(path, "save", name, pokemon, null);
}

static PokemonReport Analyse(PKM pk, string where, SaveFile? sav, GameStrings strings,
                             StorageSlotType slot = StorageSlotType.None)
{
    var la = sav is null ? new LegalityAnalysis(pk, slot) : new LegalityAnalysis(pk, sav.Personal, slot);
    var localizer = LegalityLocalizationContext.Create(la, "en");
    var problems = la.Valid ? [] : la.Report("en").Split(Environment.NewLine).Where(l => l.Length > 0).ToList();
    var notes = new List<string>();
    foreach (var result in la.Results)
    {
        if (result.Judgement == Severity.Fishy)
            notes.Add(localizer.Humanize(result));
    }
    var species = strings.specieslist[pk.Species];
    return new PokemonReport(
        where, pk.Species, species, pk.IsEgg, pk.IsEgg ? null : pk.Nickname, pk.CurrentLevel,
        pk.OriginalTrainerName, pk.TID16, pk.SID16, $"{pk.PID:X8}", la.Valid,
        Describe(la, strings), problems, notes, la.Report("en", verbose: true));
}

// What PKHeX matched the Pokemon with. A Generation III event is named by
// the details that set it apart from the others, which is how PKHeX's own
// event list tells them apart.
static EncounterReport Describe(LegalityAnalysis la, GameStrings strings)
{
    var enc = la.EncounterOriginal;
    var pidiv = la.Info.PIDIV.Type.ToString();
    var name = enc.GetEncounterName(strings.specieslist);
    if (enc is EncounterGift3 gift)
    {
        var id = gift.TID16 == ushort.MaxValue ? "any" : gift.TID16.ToString("00000");
        var trainer = string.IsNullOrWhiteSpace(gift.OriginalTrainerName) ? "the player" : gift.OriginalTrainerName;
        name += $", OT {trainer}, ID {id}, Lv{gift.Level}{(gift.IsEgg ? ", egg" : "")}, from {gift.Version}, {gift.Method}";
    }
    else if (enc is EncounterGift3Colo colo)
    {
        name += $", ID {colo.TID16:00000}, Lv{colo.Level}, from {colo.Version}"
                + (colo.IsJapaneseBonusDisk ? " (Japanese Colosseum bonus disc)" : "");
    }
    return new EncounterReport(name, enc.GetType().Name, enc.Version.ToString(), enc.LevelMin, pidiv);
}

static void PrintSummary(List<FileReport> files)
{
    foreach (var file in files)
    {
        Console.WriteLine(file.Game is null ? file.Path : $"{file.Path} ({file.Game})");
        if (file.Error is not null)
        {
            Console.WriteLine($"  cannot check it: {file.Error}");
            continue;
        }
        if (file.Pokemon.Count == 0)
            Console.WriteLine("  no Pokemon");
        foreach (var p in file.Pokemon)
        {
            var name = p.Egg ? $"Egg ({p.Species})" : p.Nickname == p.Species.ToUpperInvariant() ? p.Species : $"{p.Nickname} ({p.Species})";
            Console.WriteLine($"  {p.Where}: {name} Lv{p.Level}, OT {p.Trainer} ID {p.TrainerId:00000}/{p.SecretId:00000}: "
                              + (p.Legal ? "legal" : "NOT LEGAL"));
            Console.WriteLine($"    matched: {p.Encounter.Name} (PID/IV {p.Encounter.PidIv})");
            foreach (var problem in p.Problems)
                Console.WriteLine($"    problem: {problem}");
            foreach (var note in p.Notes)
                Console.WriteLine($"    note: {note}");
        }
    }
}

record FileReport(string Path, string Kind, string? Game, List<PokemonReport> Pokemon, string? Error);

record PokemonReport(string Where, ushort SpeciesId, string Species, bool Egg, string? Nickname, int Level,
                     string Trainer, ushort TrainerId, ushort SecretId, string Pid, bool Legal,
                     EncounterReport Encounter, List<string> Problems, List<string> Notes, string Report);

record EncounterReport(string Name, string Type, string Version, int Level, string PidIv);
