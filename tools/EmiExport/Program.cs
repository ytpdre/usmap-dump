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
    private static async Task<int> Main(string[] args)
    {
        var pakDir = Path.GetFullPath(args[0]);
        var usmapPath = Path.GetFullPath(args[1]);
        var outDir = Path.GetFullPath(args[2]);
        var mode = args.Length > 3 ? args[3].Trim().ToLowerInvariant() : "scan";
        var limit = args.Length > 4 ? int.Parse(args[4]) : 0;
        var filter = args.Length > 5 ? args[5].Trim() : "";

        Directory.CreateDirectory(outDir);
        var sw0 = Stopwatch.StartNew();
        Console.WriteLine($"[cfg] pakDir={pakDir} mode={mode} limit={limit} filter={filter}");

        var game = EGame.GAME_UE5_EA_Legacy;
        var provider = new DefaultFileProvider(pakDir, SearchOption.TopDirectoryOnly, true, new VersionContainer(game));
        if (File.Exists(usmapPath))
        {
            provider.MappingsContainer = new FileUsmapTypeMappingsProvider(usmapPath);
            Console.WriteLine("[usmap] attached " + usmapPath);
        }
        else Console.WriteLine("[usmap] missing, internal mappings only");

        provider.Initialize();
        Console.WriteLine("[init] ok " + sw0.Elapsed.TotalSeconds.ToString("F1") + "s");

        foreach (var mname in new[] { "Mount", "MountVfs" })
        {
            var mi = provider.GetType().GetMethod(mname, Type.EmptyTypes);
            if (mi == null) continue;
            try { mi.Invoke(provider, null); Console.WriteLine("[mount] " + mname + " ok"); }
            catch (Exception ex) { Console.WriteLine("[mount] " + mname + " -> " + (ex.InnerException ?? ex).Message); }
        }

        var keys = provider.Files.Keys.ToList();
        var assetKeys = keys
            .Where(k => k.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase)
                        && k.IndexOf("/Engine/", StringComparison.OrdinalIgnoreCase) < 0)
            .ToList();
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
                    if (errs <= 15) Console.WriteLine("[err] " + k + " " + e.GetType().Name + ": " + e.Message);
                }
                if (done % 500 == 0)
                {
                    Console.WriteLine($"[progress] {done}/{assetKeys.Count} errs={errs} types={counts.Count} {sw0.Elapsed.TotalSeconds:F0}s");
                    await File.WriteAllTextAsync(Path.Combine(outDir, "index.tsv"), tsv.ToString());
                }
            }
            await File.WriteAllTextAsync(Path.Combine(outDir, "index.tsv"), tsv.ToString());
            var sb = new StringBuilder();
            foreach (var kv in counts.OrderByDescending(x => x.Value))
                sb.AppendLine($"{kv.Value}\t{kv.Key}");
            await File.WriteAllTextAsync(Path.Combine(outDir, "types.txt"), sb.ToString());
            Console.WriteLine("[scan] errs=" + errs + " types=" + counts.Count);
            Console.WriteLine(sb.ToString());
            return 0;
        }

        // collect candidates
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
                    var ok = mode == "anim"
                        ? ex is UAnimationAsset
                        : (ex is USkeletalMesh || ex is USkeleton);
                    if (ok) picked.Add(ex);
                }
            }
            catch (Exception e)
            {
                loadErrs++;
                if (loadErrs <= 10) Console.WriteLine("[loaderr] " + k + " " + e.GetType().Name + ": " + e.Message);
            }
            if (limit > 0 && picked.Count >= limit) break;
        }
        Console.WriteLine($"[collect] pkgs={pkgs} loadErrs={loadErrs} picked={picked.Count} in {sw0.Elapsed.TotalSeconds:F0}s");
        foreach (var p in picked.Take(20)) Console.WriteLine("  * " + p.ExportType + " " + p.Owner?.Name + "/" + p.Name);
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
        Console.WriteLine($"[export] results={(results == null ? -1 : results.Count)} {sw0.Elapsed.TotalMinutes:F1}min");
        foreach (var f in Directory.GetFiles(outDir, "*", SearchOption.AllDirectories))
        {
            var fi = new FileInfo(f);
            Console.WriteLine("[out] " + Path.GetRelativePath(outDir, f) + " " + fi.Length);
        }
        return 0;
    }
}
