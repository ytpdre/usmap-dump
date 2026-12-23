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

    // ---------- mesh diagnostics helpers (reflection only, no hard type deps) ----------
    private static void DumpProps(object o, string label, string skipName)
    {
        if (o == null) { Console.WriteLine($"[d] {label}=null"); return; }
        foreach (var p in o.GetType().GetProperties(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance))
        {
            if (p.GetIndexParameters().Length > 0 || p.Name == skipName) continue;
            string val;
            try
            {
                var v = p.GetValue(o);
                if (v == null) val = "null";
                else if (v is System.Array arr) val = v.GetType().Name + "[" + arr.Length + "]";
                else if (v is string str) val = "\"" + str + "\"";
                else val = v.GetType().Name + "=" + v;
            }
            catch (Exception e) { val = "throw " + e.GetType().Name; }
            Console.WriteLine($"[d] {label}.{p.Name}={val}");
        }
    }

    private static object GetMember(object o, string name)
    {
        if (o == null) return null;
        var t = o.GetType();
        var pi = t.GetProperty(name);
        if (pi != null) { try { return pi.GetValue(o); } catch { return null; } }
        var fi = t.GetField(name);
        if (fi != null) { try { return fi.GetValue(o); } catch { return null; } }
        return null;
    }

    private static string PropBrief(object o, string name)
    {
        if (o == null) return "<obj-null>";
        var t = o.GetType();
        if (t.GetProperty(name) == null && t.GetField(name) == null) return "<no-member>";
        try
        {
            var v = GetMember(o, name);
            if (v == null) return "null";
            if (v is System.Array arr) return v.GetType().Name + "[" + arr.Length + "]";
            return v.GetType().Name + "=" + v;
        }
        catch (Exception e) { return "throw " + e.GetType().Name + ":" + e.Message; }
    }

    private static void DumpTags(object obj, string label)
    {
        var tags = GetMember(obj, "Properties") as System.Collections.IEnumerable;
        if (tags == null) { Console.WriteLine($"[tags] {label}=null"); return; }
        var n = 0;
        foreach (var t in tags)
        {
            n++;
            if (n > 60) break;
            Console.WriteLine($"[tags] {label}#{n} name={PropBrief(t, "Name")} type={PropBrief(t, "Type")} size={PropBrief(t, "Size")}");
        }
        Console.WriteLine($"[tags] {label} shown={n}");
    }

    private static void DumpUsmap(DefaultFileProvider dp)
    {
        var mc = GetMember(dp, "MappingsContainer");
        if (mc == null) { Console.WriteLine("[usmap] container=null"); return; }
        Console.WriteLine("[usmap] container=" + mc.GetType().FullName);
        var types = GetMember(mc, "Types");
        if (types is not System.Collections.IDictionary dict)
        {
            Console.WriteLine("[usmap] Types not dictionary: " + (types == null ? "null" : types.GetType().Name));
            return;
        }
        Console.WriteLine("[usmap] types=" + dict.Count);
        foreach (var key in new[] { "SkeletalMesh", "Skeleton", "StaticMesh" })
        {
            if (!dict.Contains(key)) { Console.WriteLine($"[usmap] type {key} missing"); continue; }
            var st = dict[key];
            var ps = GetMember(st, "Properties");
            if (ps is System.Collections.IEnumerable pe)
            {
                var names = new List<string>();
                foreach (var p in pe) names.Add(Convert.ToString(GetMember(p, "Name")));
                Console.WriteLine($"[usmap] {key} props({names.Count})={string.Join(",", names)}");
            }
            else Console.WriteLine($"[usmap] {key} props=<none> struct={st?.GetType().Name}");
        }
    }

    private static void DiagMesh(USkeletalMesh m, string outRoot)
    {
        Console.WriteLine($"[diag] ==== mesh={m.Name} cls={m.GetType().FullName}");
        DumpProps(m, "mesh", "LODModels");
        DumpTags(m, "mesh");
        var lodsProp = m.GetType().GetProperty("LODModels");
        object lodsObj = null;
        try { lodsObj = lodsProp?.GetValue(m); } catch (Exception e) { Console.WriteLine("[diag] LODModels throw " + e.GetType().Name); }
        if (lodsObj is not System.Collections.IEnumerable lods) { Console.WriteLine("[diag] LODModels=null/not-enumerable"); return; }

        var i = 0;
        foreach (var lodObj in lods)
        {
            if (lodObj == null) { Console.WriteLine($"[diag] lod{i}=null"); i++; continue; }
            Console.WriteLine($"[diag] lod{i} cls={lodObj.GetType().FullName}");
            foreach (var pn in new[] { "Indices", "VertexBufferGPUSkin", "Sections", "Chunks", "NumTexCoords", "NumVertices", "SkipLod", "RequiredBones", "ActiveBoneIndices" })
                Console.WriteLine($"[diag]   lod{i}.{pn} -> {PropBrief(lodObj, pn)}");

            var vb = (lodObj.GetType().GetProperty("VertexBufferGPUSkin"))?.GetValue(lodObj);
            if (vb != null)
            {
                foreach (var qn in new[] { "bUseFullPrecisionUVs", "bUsePackedPosition", "VertsFloat", "VertsHalf" })
                    Console.WriteLine($"[diag]     vb.{qn} -> {PropBrief(vb, qn)}");
                var gm = vb.GetType().GetMethod("GetVertexCount", Type.EmptyTypes);
                if (gm != null)
                {
                    try { Console.WriteLine($"[diag]     vb.GetVertexCount()={gm.Invoke(vb, null)}"); }
                    catch (Exception e) { Console.WriteLine($"[diag]     vb.GetVertexCount() throw {e.GetType().Name}"); }
                }
            }

            var secs = (lodObj.GetType().GetProperty("Sections"))?.GetValue(lodObj) as System.Array;
            if (secs != null && secs.Length > 0)
            {
                var s0 = secs.GetValue(0);
                foreach (var qn in new[] { "NumVertices", "BaseVertexIndex", "MaterialIndex", "FirstIndex", "NumTriangles", "SoftVertices", "BoneMap" })
                    Console.WriteLine($"[diag]     sec0.{qn} -> {PropBrief(s0, qn)}");
                var sv = (s0?.GetType().GetProperty("SoftVertices"))?.GetValue(s0) as System.Array;
                if (sv != null && sv.Length > 0)
                {
                    var v0 = sv.GetValue(0);
                    foreach (var qn in new[] { "Position", "Color" })
                        Console.WriteLine($"[diag]       soft0.{qn} -> {PropBrief(v0, qn)}");
                }
            }
            i++;
            if (i >= 2) break;
        }

        try
        {
            var sess = new ExportSession { MaxDegreeOfParallelism = 1 };
            sess.Add(m);
            var dir = Path.Combine(outRoot, "meshdiag");
            Directory.CreateDirectory(dir);
            var rr = sess.RunAsync(dir, new ExportOptions(meshFormat: EMeshFormat.ActorX, exportMaterials: false)).GetAwaiter().GetResult();
            foreach (var r in rr)
            {
                Console.WriteLine($"[diag-exp] ok={r.Success} files={string.Join(",", r.DiskFilePaths ?? new List<string>())}");
                if (r.Error != null)
                {
                    Console.WriteLine("[diag-exp] " + r.Error.GetType().FullName + ": " + r.Error.Message);
                    var st = r.Error.StackTrace ?? "";
                    foreach (var line in st.Split('\n').Take(20)) Console.WriteLine("[diag-exp-stack] " + line.Trim());
                    var inner = r.Error.InnerException;
                    while (inner != null)
                    {
                        Console.WriteLine("[diag-exp-inner] " + inner.GetType().FullName + ": " + inner.Message);
                        inner = inner.InnerException;
                    }
                }
            }
        }
        catch (Exception e)
        {
            Console.WriteLine("[diag-exp-ex] " + e.GetType().FullName + ": " + e.Message);
            var st = e.StackTrace ?? "";
            foreach (var line in st.Split('\n').Take(20)) Console.WriteLine("[diag-exp-ex-stack] " + line.Trim());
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
            try
            {
                Console.WriteLine("[probe] branch entered statics=" + statics.Count + " sounds=" + sounds.Count);
                var probeLog = Path.Combine(outDir, "probe.txt");
                ProbeX.Dump(statics, "static", 2, probeLog);
                ProbeX.Dump(sounds, "sound", 3, probeLog);
                ProbeX.Dump(morphs, "morph", 2, probeLog);
                ProbeX.Dump(meshes, "skm", 1, probeLog);
                Console.WriteLine("[probe] done file=" + probeLog + " exists=" + File.Exists(probeLog));
            }
            catch (Exception ex) { Console.WriteLine("[probe-err] " + ex); }
            foreach (var so in statics.Take(6))
            {
                try
                {
                    var ty = so.GetType();
                    var rd = ty.GetProperty("RenderData")?.GetValue(so);
                    object lods = null, nanite = null, bounds = null;
                    if (rd != null) { var rt = rd.GetType(); lods = rt.GetProperty("LODs")?.GetValue(rd); nanite = rt.GetProperty("NaniteResources")?.GetValue(rd); bounds = rt.GetProperty("Bounds")?.GetValue(rd); }
                    var ln = lods is Array ar ? ar.Length : -1;
                    Console.WriteLine($"[sm] {so.Name} type={ty.Name} renderData={(rd == null ? "null" : rd.GetType().Name)} lods={ln} nanite={(nanite != null)} bounds={(bounds != null)}");
                }
                catch (Exception ex) { Console.WriteLine($"[sm] {so.Name} ERR {ex.GetType().Name}"); }
            }
            foreach (var so in sounds.Take(3))
            {
                try
                {
                    var ty = so.GetType();
                    var fmt = ty.GetProperty("CompressedFormatData")?.GetValue(so);
                    var raw = ty.GetProperty("RawData")?.GetValue(so);
                    var cnt = -1;
                    if (fmt != null) { var f2 = fmt.GetType().GetProperty("Formats")?.GetValue(fmt) as System.Collections.ICollection; cnt = f2?.Count ?? -1; }
                    Console.WriteLine($"[sw] {so.Name} type={ty.Name} fmt={cnt} raw={(raw == null ? "null" : "ok")}");
                }
                catch (Exception ex) { Console.WriteLine($"[sw] {so.Name} ERR {ex.GetType().Name}"); }
            }
            foreach (var so in meshes.Take(2))
            {
                try
                {
                    var ty = so.GetType();
                    var mt = ty.GetProperty("MorphTargets")?.GetValue(so) as System.Collections.ICollection;
                    Console.WriteLine($"[mm] {so.Name} type={ty.Name} morphTargets={(mt == null ? -1 : mt.Count)}");
                }
                catch (Exception ex) { Console.WriteLine($"[mm] {so.Name} ERR {ex.GetType().Name}"); }
            }
        }
        if (wantStatic && statics.Count > 0)
        {
            var r3 = Extra.ExportMeshes(statics, Path.Combine(outDir, "static"), "static", limit, 4);
            DumpResults(r3, "static");
        }
        if (wantSound) Extra.ExportSounds(sounds, outDir);
        if (wantMorph) Extra.ExportMorphs(meshes, morphs, outDir);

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

    private static int loadLog = 0;
}
