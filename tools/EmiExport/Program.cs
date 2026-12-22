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

    private static void DumpResults(IReadOnlyList<ExportResult> results, string label)
    {
        var ok = results.Count(r => r.Success);
        var fail = results.Count - ok;
        Console.WriteLine($"[{label}] total={results.Count} ok={ok} fail={fail}");
        foreach (var r in results.Where(r => r.Success).Take(5))
            Console.WriteLine($"  [ok] {r.ObjectPath} -> {string.Join(",", r.DiskFilePaths ?? new List<string>())}");
        foreach (var r in results.Where(r => !r.Success).Take(3))
        {
            Console.WriteLine($"  [fail] {r.ObjectPath} :: {r.Error?.GetType().Name}: {r.Error?.Message}");
            var st = r.Error?.StackTrace ?? "";
            foreach (var line in st.Split('\n').Take(12)) Console.WriteLine("      " + line.Trim());
        }
    }

    private static async Task<int> Main(string[] args)
    {
        PakDir = Path.GetFullPath(args[0]);
        UsmapPath = Path.GetFullPath(args[1]);
        var outDir = Path.GetFullPath(args[2]);
        var mode = args.Length > 3 ? args[3].Trim().ToLowerInvariant() : "all";
        var limit = args.Length > 4 ? int.Parse(args[4]) : 0;
        var filter = args.Length > 5 ? args[5].Trim() : "";
        var forcedGame = args.Length > 6 ? args[6].Trim() : "";
        Directory.CreateDirectory(outDir);
        var sw = Stopwatch.StartNew();
        Console.WriteLine($"[cfg] pakDir={PakDir} mode={mode} limit={limit} filter={filter} forcedGame={forcedGame}");

        var games = Enum.GetValues<EGame>().Where(g => g.ToString().Contains("UE5")).ToList();
        var game = EGame.GAME_UE5_EA_Legacy;
        var useUsmap = true;

        if (mode == "probe")
        {
            var probeP = Make(EGame.GAME_UE5_EA_Legacy, true);
            var samples = probeP.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                       && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0)
                                            .Take(12).ToList();
            probeP.Dispose();
            var order = new List<EGame>();
            foreach (var name in new[] { "GAME_UE5_9", "GAME_UE5_8", "GAME_UE5_7", "GAME_UE5_6", "GAME_UE5_5", "GAME_UE5_4", "GAME_UE5_3", "GAME_UE5_2", "GAME_UE5_1", "GAME_UE5_0", "GAME_UE5_EA", "GAME_UE5_EA_Legacy" })
                if (Enum.TryParse<EGame>(name, true, out var g) && !order.Contains(g)) order.Add(g);
            foreach (var g in games) if (!order.Contains(g)) order.Add(g);
            var bestOk = -1;
            foreach (var g in order)
            {
                var ok = 0;
                try
                {
                    var p = Make(g, true);
                    foreach (var s in samples) { try { p.LoadPackage(s).GetExports().ToList(); ok++; } catch { } }
                    p.Dispose();
                }
                catch { }
                Console.WriteLine($"[probe] {g} ok={ok}/{samples.Count}");
                if (ok > bestOk) { bestOk = ok; game = g; }
            }
            Console.WriteLine($"[winner] {game} ok={bestOk}");
            mode = "all";
        }

        if (!string.IsNullOrEmpty(forcedGame) && Enum.TryParse<EGame>(forcedGame, true, out var fg)) game = fg;
        Console.WriteLine($"[game] {game} usmap={useUsmap}");

        var provider = Make(game, useUsmap);
        var assetKeys = provider.Files.Keys.Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                                                       && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0).ToList();
        Console.WriteLine($"[files] uasset={assetKeys.Count}");

        var anims = new List<UObject>();
        var meshes = new List<UObject>();
        var skeletons = new List<UObject>();
        var typeCounts = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        var loadErrs = 0;
        var done = 0;
        foreach (var k in assetKeys)
        {
            done++;
            if (!string.IsNullOrEmpty(filter) && k.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            try
            {
                foreach (var ex in provider.LoadPackage(k).GetExports())
                {
                    var t = ex.ExportType ?? ex.GetType().Name;
                    typeCounts[t] = typeCounts.GetValueOrDefault(t) + 1;
                    if (ex is UAnimationAsset) anims.Add(ex);
                    else if (ex is USkeletalMesh) meshes.Add(ex);
                    else if (ex is USkeleton) skeletons.Add(ex);
                }
            }
            catch (Exception e)
            {
                loadErrs++;
                if (loadErrs <= 5) Console.WriteLine("[loaderr] " + k + " " + e.GetType().Name + ": " + e.Message);
            }
            if (done % 500 == 0)
                Console.WriteLine($"[progress] {done}/{assetKeys.Count} anims={anims.Count} meshes={meshes.Count} skels={skeletons.Count} errs={loadErrs} {sw.Elapsed.TotalSeconds:F0}s");
            if (limit > 0 && anims.Count + meshes.Count >= limit) break;
        }
        Console.WriteLine($"[collect] anims={anims.Count} meshes={meshes.Count} skels={skeletons.Count} loadErrs={loadErrs}");
        var top = new StringBuilder();
        foreach (var kv in typeCounts.OrderByDescending(x => x.Value).Take(40)) top.AppendLine($"{kv.Value}\t{kv.Key}");
        Console.WriteLine("[types]\n" + top);
        await File.WriteAllTextAsync(Path.Combine(outDir, "types.txt"), top.ToString());

        var wantMesh = mode is "mesh" or "all";
        var wantAnim = mode is "anim" or "all";

        if (wantMesh && meshes.Count + skeletons.Count > 0)
        {
            var meshOut = Path.Combine(outDir, "mesh");
            var meshes2 = limit > 0 ? meshes.Take(limit).ToList() : meshes;
            var session = new ExportSession { MaxDegreeOfParallelism = 4 };
            foreach (var o in meshes2.Concat(skeletons)) { try { session.Add(o); } catch (Exception e) { Console.WriteLine("[queue-err] " + o.Name + " " + e.Message); } }
            Console.WriteLine($"[mesh] queued={session.TotalQueued} -> {meshOut}");
            var r1 = await session.RunAsync(meshOut, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false));
            DumpResults(r1, "mesh");
        }

        if (wantAnim && anims.Count > 0)
        {
            var animOut = Path.Combine(outDir, "anim");
            var anims2 = limit > 0 ? anims.Take(limit).ToList() : anims;
            var session = new ExportSession { MaxDegreeOfParallelism = 4 };
            foreach (var o in anims2) { try { session.Add(o); } catch (Exception e) { Console.WriteLine("[queue-err] " + o.Name + " " + e.Message); } }
            Console.WriteLine($"[anim] queued={session.TotalQueued} -> {animOut}");
            var r2 = await session.RunAsync(animOut, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false));
            DumpResults(r2, "anim");
        }

        foreach (var f in Directory.GetFiles(outDir, "*", SearchOption.AllDirectories).Take(40))
            Console.WriteLine($"[file] {Path.GetRelativePath(outDir, f)} {new FileInfo(f).Length}");
        var totalBytes = Directory.GetFiles(outDir, "*", SearchOption.AllDirectories).Sum(f => new FileInfo(f).Length);
        Console.WriteLine($"[done] filesize={totalBytes / 1048576}MB elapsed={sw.Elapsed.TotalMinutes:F1}min");
        return 0;
    }
}
