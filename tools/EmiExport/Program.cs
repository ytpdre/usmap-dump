using System.Diagnostics;
using System.Text;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Exports.Animation;
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;
using CUE4Parse.UE4.Versions;
using CUE4Parse_Conversion;
using CUE4Parse_Conversion.Options;

internal static class Program
{
    private static string PakDir = "";
    private static string UsmapPath = "";
    private static DefaultFileProvider Make(EGame game, bool withUsmap)
    {
        var p = new DefaultFileProvider(PakDir, SearchOption.TopDirectoryOnly, true, new VersionContainer(game));
        if (withUsmap && File.Exists(UsmapPath))
            p.MappingsContainer = new FileUsmapTypeMappingsProvider(UsmapPath);
        p.Initialize();
        foreach (var mname in new[] { "Mount", "MountVfs" })
        {
            var mi = p.GetType().GetMethod(mname, Type.EmptyTypes);
            if (mi == null) continue;
            try { mi.Invoke(p, null); } catch { }
        }
        return p;
    }

    private static async Task<int> Main(string[] args)
    {
        PakDir = Path.GetFullPath(args[0]);
        UsmapPath = Path.GetFullPath(args[1]);
        var outDir = Path.GetFullPath(args[2]);
        var mode = args.Length > 3 ? args[3].Trim().ToLowerInvariant() : "scan";
        var limit = args.Length > 4 ? int.Parse(args[4]) : 0;
        var filter = args.Length > 5 ? args[5].Trim() : "";
        var forcedGame = args.Length > 6 ? args[6].Trim() : "";
        Directory.CreateDirectory(outDir);
        var sw = Stopwatch.StartNew();
        Console.WriteLine($"[cfg] pakDir={PakDir} mode={mode} limit={limit} filter={filter} forcedGame={forcedGame}");

        var games = Enum.GetValues<EGame>().Where(g => g.ToString().Contains("UE5")).ToList();
        Console.WriteLine("[games] " + string.Join(", ", games));

        var game = EGame.GAME_UE5_EA_Legacy;
        var useUsmap = true;
        var bestOk = -1;
        var bestGame = EGame.GAME_UE5_EA_Legacy;
        var bestUsmap = true;

        if (mode == "probe")
        {
            var probeP = Make(EGame.GAME_UE5_EA_Legacy, true);
            var allKeys = probeP.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                       && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0).ToList();
            var samples = allKeys.Take(12).ToList();
            Console.WriteLine($"[files] uasset={allKeys.Count} sample={samples.Count}");
            foreach (var s in samples) Console.WriteLine("  sample: " + s);
            probeP.Dispose();

            var order = new List<EGame>();
            foreach (var name in new[] { "GAME_UE5_6", "GAME_UE5_5", "GAME_UE5_4", "GAME_UE5_3", "GAME_UE5_2", "GAME_UE5_1", "GAME_UE5_0", "GAME_UE5_EA_Legacy" })
                if (Enum.TryParse<EGame>(name, true, out var g) && !order.Contains(g)) order.Add(g);
            foreach (var g in games) if (!order.Contains(g)) order.Add(g);

            foreach (var g in order)
            {
                foreach (var wu in new[] { true, false })
                {
                    var ok = 0; var fail = 0; var firstErr = "";
                    try
                    {
                        var p = Make(g, wu);
                        foreach (var s in samples)
                        {
                            try
                            {
                                var exps = p.LoadPackage(s).GetExports().ToList();
                                ok++;
                                if (ok == 1) Console.WriteLine($"    [ok-sample] {s} exports={exps.Count} types={string.Join("|", exps.Select(e => e.ExportType).Distinct().Take(6))}");
                            }
                            catch (Exception e) { fail++; if (firstErr == "") firstErr = e.GetType().Name + ": " + e.Message; }
                        }
                        p.Dispose();
                    }
                    catch (Exception e) { firstErr = "INIT " + e.GetType().Name + ": " + e.Message; }
                    Console.WriteLine($"[probe] {g} usmap={wu} ok={ok} fail={fail} :: {firstErr}");
                    if (ok > bestOk) { bestOk = ok; bestGame = g; bestUsmap = wu; }
                }
            }
            Console.WriteLine($"[winner] {bestGame} usmap={bestUsmap} ok={bestOk}/{samples.Count}");
            game = bestGame; useUsmap = bestUsmap;
            if (bestOk <= 0) { Console.WriteLine("[probe] no version could load packages"); return 3; }
        }

        if (!string.IsNullOrEmpty(forcedGame) && Enum.TryParse<EGame>(forcedGame, true, out var fg)) game = fg;
        Console.WriteLine($"[game] {game} usmap={useUsmap}");
        var provider = Make(game, useUsmap);
        var keys = provider.Files.Keys.ToList();
        var assetKeys = keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                        && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0).ToList();
        Console.WriteLine($"[files] total={keys.Count} uasset={assetKeys.Count}");

        if (mode == "scan")
        {
            var counts = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
            var errs = 0;
            var tsv = new StringBuilder();
            var done = 0;
            foreach (var k in assetKeys)
            {
                done++;
                try
                {
                    var pkg = provider.LoadPackage(k);
                    foreach (var ex in pkg.GetExports())
                    {
                        var t = ex.ExportType ?? ex.GetType().Name;
                        counts[t] = counts.GetValueOrDefault(t) + 1;
                        tsv.Append(k).Append('\t').Append(t).Append('\t').Append(ex.Name).Append('\n');
                    }
                }
                catch (Exception e)
                {
                    errs++;
                    if (errs <= 10) Console.WriteLine("[err] " + k + " " + e.GetType().Name + ": " + e.Message);
                }
                if (done % 500 == 0)
                {
                    Console.WriteLine($"[progress] {done}/{assetKeys.Count} errs={errs} types={counts.Count} {sw.Elapsed.TotalSeconds:F0}s");
                    await File.WriteAllTextAsync(Path.Combine(outDir, "index.tsv"), tsv.ToString());
                }
            }
            await File.WriteAllTextAsync(Path.Combine(outDir, "index.tsv"), tsv.ToString());
            var sb = new StringBuilder();
            foreach (var kv in counts.OrderByDescending(x => x.Value)) sb.AppendLine($"{kv.Value}\t{kv.Key}");
            await File.WriteAllTextAsync(Path.Combine(outDir, "types.txt"), sb.ToString());
            Console.WriteLine("[scan] errs=" + errs + " types=" + counts.Count);
            Console.WriteLine(sb.ToString());
            return 0;
        }

        var picked = new List<UObject>();
        var pkgs = 0;
        var loadErrs = 0;
        foreach (var k in assetKeys)
        {
            if (!string.IsNullOrEmpty(filter) && k.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            try
            {
                var exps = provider.LoadPackage(k).GetExports().ToList();
                pkgs++;
                foreach (var ex in exps)
                {
                    var hit = mode == "anim" ? ex is UAnimationAsset : (ex is USkeletalMesh || ex is USkeleton);
                    if (hit) picked.Add(ex);
                }
            }
            catch (Exception e)
            {
                loadErrs++;
                if (loadErrs <= 5) Console.WriteLine("[loaderr] " + k + " " + e.GetType().Name + ": " + e.Message);
            }
            if (limit > 0 && picked.Count >= limit) break;
        }
        Console.WriteLine($"[collect] pkgs={pkgs} loadErrs={loadErrs} picked={picked.Count} {sw.Elapsed.TotalSeconds:F0}s");
        foreach (var p in picked.Take(15)) Console.WriteLine("  * " + p.ExportType + " " + p.Owner?.Name + "/" + p.Name);
        if (picked.Count == 0) return 4;

        var fmt = mode == "anim" ? EMeshFormat.ActorX : EMeshFormat.Gltf2;
        var options = new ExportOptions(meshFormat: fmt, exportMaterials: mode != "anim");
        var session = new ExportSession { MaxDegreeOfParallelism = 4 };
        var queued = 0;
        foreach (var obj in picked)
        {
            try { session.Add(obj); queued++; }
            catch (Exception e) { Console.WriteLine("[queue-err] " + obj.Name + " " + e.GetType().Name + ": " + e.Message); }
        }
        Console.WriteLine($"[queue] queued={queued} format={fmt}");
        var results = await session.RunAsync(outDir, options);
        Console.WriteLine($"[export] results={(results == null ? -1 : results.Count)} {sw.Elapsed.TotalMinutes:F1}min");
        foreach (var f in Directory.GetFiles(outDir, "*", SearchOption.AllDirectories))
        {
            var fi = new FileInfo(f);
            Console.WriteLine("[out] " + Path.GetRelativePath(outDir, f) + " " + fi.Length);
        }
        return 0;
    }
}
