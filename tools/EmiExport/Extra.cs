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

    public static void ExportSoundsStrong(IEnumerable<UObject> objs, string outDir) => ProbeX.ExportSoundsStrong(objs, outDir);
    public static void ExportMorphsStrong(List<UObject> meshes, List<UObject> morphObjs, string outDir) => ProbeX.ExportMorphsStrong(meshes, morphObjs, outDir);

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

    internal static object? Member(object? o, string name)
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

    // ---------- strong typed exports ----------
    private static byte[]? BulkBytes(object? bulk)
    {
        if (bulk == null) return null;
        try
        {
            var t = bulk.GetType();
            var p = t.GetProperty("Data", BindingFlags.Public | BindingFlags.Instance | BindingFlags.NonPublic);
            var v = p?.GetValue(bulk) as byte[];
            if (v != null && v.Length > 0) return v;
        }
        catch { }
        return null;
    }

    public static void ExportSoundsStrong(IEnumerable<UObject> objs, string outDir)
    {
        var dir = Path.Combine(outDir, "sound");
        Directory.CreateDirectory(dir);
        var idx = new StringBuilder("name\tformat\tbytes\tfile\tinternal\n");
        int ok = 0, empty = 0, err = 0;
        foreach (var o in objs)
        {
            try
            {
                byte[]? data = null; string fmt = "none";
                var cfd = Member(o, "CompressedFormatData");
                var formats = cfd == null ? null : Member(cfd, "Formats") as IDictionary;
                if (formats != null && formats.Count > 0)
                {
                    foreach (DictionaryEntry de in formats)
                    {
                        var d = BulkBytes(de.Value);
                        if (d != null && d.Length > (data?.Length ?? 0)) { data = d; fmt = (de.Key?.ToString() ?? "fmt"); }
                    }
                }
                if (data == null)
                {
                    var rd = BulkBytes(Member(o, "RawData"));
                    if (rd != null && rd.Length > 0) { data = rd; fmt = "pcm"; }
                }
                if (data == null)
                {
                    var rpd = Member(o, "RunningPlatformData");
                    var chunks = rpd == null ? null : Member(rpd, "Chunks") as IEnumerable;
                    if (chunks != null)
                    {
                        var ms = new MemoryStream();
                        int used = 0;
                        foreach (var ch in chunks)
                        {
                            var bb = BulkBytes(Member(ch, "BulkData"));
                            if (bb != null && bb.Length > 0) { ms.Write(bb, 0, bb.Length); used++; }
                        }
                        if (ms.Length > 0) { data = ms.ToArray(); fmt = "streamed" + used; }
                    }
                }
                string fname = "";
                if (data != null && data.Length > 0)
                {
                    var safe = string.Concat((o.Name ?? "sound").Split(Path.GetInvalidFileNameChars()));
                    var ext = fmt.ToLowerInvariant() switch { "opus" => "opus", "ogg" => "ogg", "vorbis" => "ogg", "adpcm" => "wav", "pcm" => "pcm", "binkaudio" => "binka", _ => "bin" };
                    if (fmt.StartsWith("streamed") && data.Length > 12)
                    {
                        if (data[0] == (byte)'O' && data[1] == (byte)'g' && data[2] == (byte)'g') ext = "ogg";
                        else if (data[0] == (byte)'R' && data[1] == (byte)'I' && data[2] == (byte)'F' && data[3] == (byte)'F') ext = "wav";
                        else ext = "bin";
                    }
                    fname = safe + "." + ext;
                    File.WriteAllBytes(Path.Combine(dir, fname), data);
                    ok++;
                }
                else empty++;
                idx.AppendLine($"{o.Name}\t{fmt}\t{data?.Length ?? 0}\t{fname}\t{(o.ExportType ?? o.GetType().Name)}");
            }
            catch (Exception ex) { err++; if (err <= 5) Console.WriteLine($"[sound-err] {o?.Name} {ex.GetType().Name}: {ex.Message}"); }
        }
        File.WriteAllText(Path.Combine(dir, "sound_index.tsv"), idx.ToString());
        Console.WriteLine($"[sound] total={ok + empty + err} exported={ok} empty={empty} err={err}");
    }

    public static void ExportMorphsStrong(List<UObject> meshes, List<UObject> morphObjs, string outDir)
    {
        var dir = Path.Combine(outDir, "morph");
        Directory.CreateDirectory(dir);
        var idx = new StringBuilder("source\tmorph\tlod\tverts\tbaseMeshVerts\tbytes\tchannel\n");
        int ok = 0, empty = 0, err = 0, compLods = 0, diag = 0;
        foreach (var o in morphObjs.Cast<UObject>().Concat(meshes))
        {
            try
            {
                if (diag < 3) { Console.WriteLine($"[morph-diag] {o.Name} " + MorphCompressed.Describe(o)); diag++; }
                var lods = Member(o, "MorphLODModels") as IEnumerable;
                var cm = MorphCompressed.GetCompressedModels(o);
                if (lods == null && cm == null) { empty++; idx.AppendLine($"{o.Name}\t\t\t0\t0\t0\tnone"); continue; }
                int total = 0;
                if (lods != null)
                {
                    int i = 0;
                    foreach (var lod in lods)
                    {
                        var verts = Member(lod, "Vertices") as IEnumerable;
                        var list = new List<byte>();
                        int vc = 0;
                        string chan = "lodmodel";
                        if (verts != null)
                        {
                            foreach (var v in verts)
                            {
                                var pd = Member(v, "PositionDelta");
                                var td = Member(v, "TangentZDelta");
                                var si = Member(v, "SourceIdx");
                                float px = ToF(Member(pd, "X")), py = ToF(Member(pd, "Y")), pz = ToF(Member(pd, "Z"));
                                float tx = ToF(Member(td, "X")), ty = ToF(Member(td, "Y")), tz = ToF(Member(td, "Z"));
                                foreach (var f in new[] { px, py, pz, tx, ty, tz }) list.AddRange(BitConverter.GetBytes(f));
                                list.AddRange(BitConverter.GetBytes(System.Convert.ToUInt32(si ?? 0u)));
                                vc++;
                            }
                        }
                        if (list.Count == 0 && cm != null && i < cm.Count)
                        {
                            var deltas = MorphCompressed.DecodeLod(cm[i]);
                            foreach (var d in deltas)
                            {
                                foreach (var f in new[] { d.PX, d.PY, d.PZ, d.TX, d.TY, d.TZ }) list.AddRange(BitConverter.GetBytes(f));
                                list.AddRange(BitConverter.GetBytes(d.Index));
                            }
                            vc = deltas.Count;
                            chan = "compressed";
                            if (vc > 0) compLods++;
                        }
                        var bmv = Member(lod, "NumBaseMeshVerts");
                        idx.AppendLine($"{o.Name}\t{o.Name}\t{i}\t{vc}\t{bmv}\t{list.Count}\t{chan}");
                        if (list.Count > 0)
                        {
                            var safe = string.Concat((o.Name ?? "morph").Split(Path.GetInvalidFileNameChars()));
                            File.WriteAllBytes(Path.Combine(dir, $"{safe}.lod{i}.morphdelta.bin"), list.ToArray());
                            total++;
                        }
                        i++;
                    }
                }
                else if (cm != null)
                {
                    for (int k = 0; k < cm.Count; k++)
                    {
                        var deltas = MorphCompressed.DecodeLod(cm[k]);
                        var list = new List<byte>();
                        foreach (var d in deltas)
                        {
                            foreach (var f in new[] { d.PX, d.PY, d.PZ, d.TX, d.TY, d.TZ }) list.AddRange(BitConverter.GetBytes(f));
                            list.AddRange(BitConverter.GetBytes(d.Index));
                        }
                        idx.AppendLine($"{o.Name}\t{o.Name}\t{k}\t{deltas.Count}\t0\t{list.Count}\tcompressed");
                        if (list.Count > 0)
                        {
                            var safe = string.Concat((o.Name ?? "morph").Split(Path.GetInvalidFileNameChars()));
                            File.WriteAllBytes(Path.Combine(dir, $"{safe}.lod{k}.morphdelta.bin"), list.ToArray());
                            total++;
                            compLods++;
                        }
                    }
                }
                if (total > 0) ok++; else empty++;
            }
            catch (Exception ex) { err++; if (err <= 5) Console.WriteLine($"[morph-err] {o?.Name} {ex.GetType().Name}: {ex.Message}"); }
        }
        File.WriteAllText(Path.Combine(dir, "morph_index.tsv"), idx.ToString());
        int withCompressed = 0;
        foreach (var o in morphObjs) { if (MorphCompressed.GetCompressedModels(o) != null) withCompressed++; }
        Console.WriteLine($"[morph] objs={ok + empty + err} withData={ok} empty={empty} err={err} compressedLods={compLods} compressedObjs={withCompressed}");
    }

    private static object? Member(object? o, string name) => Extra.Member(o, name);

    private static float ToF(object? o)
    {
        try { return o == null ? 0f : System.Convert.ToSingle(o); } catch { return 0f; }
    }
}
