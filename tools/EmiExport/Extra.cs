using System.Collections;
using System.Reflection;
using System.Text;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse_Conversion;
using CUE4Parse_Conversion.Options;

internal static class Extra
{
    public static IReadOnlyList<ExportResult> ExportMeshes(IEnumerable<UObject> objs, string outDir, string label, int limit, int parallel)
    {
        Directory.CreateDirectory(outDir);
        var session = new ExportSession { MaxDegreeOfParallelism = parallel };
        int queued = 0, qerr = 0;
        foreach (var o in limit > 0 ? objs.Take(limit) : objs)
        {
            try { session.Add(o); queued++; }
            catch (Exception e)
            {
                qerr++;
                if (qerr <= 5) Console.WriteLine($"[{label}-queue-err] {o?.Name} {e.GetType().Name}: {e.Message}");
            }
        }
        Console.WriteLine($"[{label}] queued={queued} queueErr={qerr} -> {outDir}");
        var fmtName = Enum.GetNames(typeof(EMeshFormat)).FirstOrDefault(n => n.IndexOf("ltf", StringComparison.OrdinalIgnoreCase) >= 0) ?? "ActorX";
        var fmt = (EMeshFormat)Enum.Parse(typeof(EMeshFormat), fmtName);
        Console.WriteLine($"[{label}] meshFormat={fmt} (available: {string.Join(",", Enum.GetNames(typeof(EMeshFormat)))})");
        var opts = new ExportOptions(meshFormat: fmt, exportMaterials: true);
        try
        {
            return session.RunAsync(outDir, opts).GetAwaiter().GetResult();
        }
        catch (Exception e)
        {
            Console.WriteLine($"[{label}-run-err] {e.GetType().Name}: {e.Message}");
            return new List<ExportResult>();
        }
    }

    private static byte[] FindBytes(object o)
    {
        byte[] best = null;
        if (o == null) return null;
        foreach (var p in o.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance))
        {
            if (p.GetIndexParameters().Length > 0) continue;
            if (p.PropertyType != typeof(byte[])) continue;
            try
            {
                var v = (byte[])p.GetValue(o);
                if (v != null && v.Length > 0 && (best == null || v.Length > best.Length)) best = v;
            }
            catch { }
        }
        return best;
    }

    private static object Member(object o, string name)
    {
        if (o == null) return null;
        try
        {
            var pi = o.GetType().GetProperty(name);
            if (pi != null) return pi.GetValue(o);
            var fi = o.GetType().GetField(name);
            if (fi != null) return fi.GetValue(o);
        }
        catch { }
        return null;
    }

    public static void ExportSounds(IEnumerable<UObject> objs, string outDir)
    {
        var dir = Path.Combine(outDir, "sound");
        Directory.CreateDirectory(dir);
        var idx = new StringBuilder("name\text\tduration\tchannels\trate\tbytes\tfile\n");
        int ok = 0, empty = 0, err = 0;
        foreach (var o in objs)
        {
            try
            {
                var data = FindBytes(o);
                var dur = Member(o, "Duration");
                var ch = Member(o, "NumChannels");
                var rate = Member(o, "SampleRate");
                var ext = data != null ? (Member(o, "SoundAssetCompressionType")?.ToString() ?? "bin") : "none";
                string file = "";
                if (data != null && data.Length > 0)
                {
                    var safe = string.Join("_", (o.Name ?? "sound").Split(Path.GetInvalidFileNameChars()));
                    file = Path.Combine(dir, $"{safe}.{ext.ToLowerInvariant()}.bin");
                    File.WriteAllBytes(file, data);
                    ok++;
                }
                else empty++;
                idx.AppendLine($"{o.Name}\t{ext}\t{dur}\t{ch}\t{rate}\t{data?.Length ?? 0}\t{(file.Length > 0 ? Path.GetFileName(file) : "")}");
            }
            catch (Exception e)
            {
                err++;
                if (err <= 5) Console.WriteLine($"[sound-err] {o?.Name} {e.GetType().Name}: {e.Message}");
            }
        }
        File.WriteAllText(Path.Combine(dir, "sound_index.tsv"), idx.ToString());
        Console.WriteLine($"[sound] total={ok + empty + err} exported={ok} empty={empty} err={err}");
    }

    public static void ExportMorphs(List<UObject> meshes, List<UObject> morphObjs, string outDir)
    {
        var dir = Path.Combine(outDir, "morph");
        Directory.CreateDirectory(dir);
        var idx = new StringBuilder("mesh\tmorphCount\tmorphNames\n");
        int withMorph = 0, totalMorph = 0, err = 0;
        foreach (var m in meshes)
        {
            try
            {
                var arr = Member(m, "MorphTargets") as IEnumerable;
                if (arr == null) { idx.AppendLine($"{m.Name}\t0\t"); continue; }
                var names = new List<string>();
                foreach (var e in arr)
                {
                    var nm = Member(e, "Name") ?? e?.ToString();
                    if (nm != null) names.Add(nm.ToString());
                }
                totalMorph += names.Count;
                if (names.Count > 0) withMorph++;
                idx.AppendLine($"{m.Name}\t{names.Count}\t{string.Join("|", names.Take(64))}");
            }
            catch (Exception ex)
            {
                err++;
                if (err <= 5) Console.WriteLine($"[morph-err] {m?.Name} {ex.GetType().Name}: {ex.Message}");
            }
        }
        var names2 = new StringBuilder("name\n");
        foreach (var o in morphObjs) names2.AppendLine(o?.Name ?? "");
        File.WriteAllText(Path.Combine(dir, "morph_by_mesh.tsv"), idx.ToString());
        File.WriteAllText(Path.Combine(dir, "morph_targets.tsv"), names2.ToString());
        Console.WriteLine($"[morph] meshes={meshes.Count} withMorph={withMorph} morphTargets={totalMorph} standalone={morphObjs.Count} err={err}");
    }
}

internal static class ProbeX
{
    static string Desc(object v)
    {
        if (v == null) return "null";
        var t = v.GetType();
        if (v is byte[] b) return "byte[" + b.Length + "]";
        if (v is IEnumerable e && !(v is string))
        {
            int n = 0; object first = null;
            foreach (var x in e) { if (first == null) first = x; n++; if (n > 2000) break; }
            var ft = first?.GetType().Name ?? "-";
            return $"{t.Name}[{n}]<{ft}>";
        }
        if (v is string s) return "str:" + (s.Length > 40 ? s.Substring(0, 40) : s);
        if (t.IsPrimitive || v is decimal) return t.Name + ":" + v;
        return t.Name;
    }

    public static void Dump(IEnumerable<UObject> objs, string label, int take = 3, string logPath = null)
    {
        int i = 0;
        foreach (var o in objs)
        {
            if (i++ >= take) break;
            var line = new StringBuilder();
            line.AppendLine($"=== probe {label} {o?.Name} ({o?.ExportType})");
            foreach (var p in o.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance))
            {
                if (p.GetIndexParameters().Length > 0) continue;
                object v; try { v = p.GetValue(o); } catch (Exception ex) { line.AppendLine($"   {p.Name} ({p.PropertyType.Name}) THROW {ex.GetType().Name}"); continue; }
                line.AppendLine($"   {p.Name} ({p.PropertyType.Name}) = {Desc(v)}");
            }
            var s = line.ToString();
            Console.WriteLine(s);
            if (logPath != null) { try { File.AppendAllText(logPath, s); } catch { } }
        }
    }
}
