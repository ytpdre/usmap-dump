"""生成单文件 viewer.html（three.js），配合 manifest.json 与同目录 GLB 使用。

用法: python3 mkviewer.py manifest.json out/viewer.html [title]
"""
import json
import sys


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
  * { box-sizing: border-box; }
  html,body { margin:0; height:100%; background:#15171c; color:#d8dde6;
              font:13px/1.5 -apple-system,"Segoe UI",Roboto,"Microsoft YaHei",sans-serif; }
  #app { display:flex; height:100%; }
  #side { width:320px; min-width:240px; border-right:1px solid #262b35; display:flex; flex-direction:column; }
  #side h1 { font-size:13px; margin:0; padding:10px 12px; border-bottom:1px solid #262b35; color:#9fb0c8; font-weight:600; }
  #q { margin:8px; padding:6px 8px; background:#1d212a; border:1px solid #2b3140; color:#d8dde6; border-radius:4px; }
  #list { overflow:auto; flex:1; }
  .item { padding:6px 12px; cursor:pointer; border-bottom:1px solid #1c2029; white-space:nowrap;
          overflow:hidden; text-overflow:ellipsis; color:#b9c4d4; }
  .item:hover { background:#1e2530; }
  .item.on { background:#24303f; color:#fff; }
  .tag { color:#6f7f95; font-size:11px; }
  #main { flex:1; position:relative; }
  canvas { display:block; }
  #bar { position:absolute; left:0; right:0; bottom:0; padding:8px 12px; display:flex; gap:10px;
         align-items:center; background:linear-gradient(transparent,#0e1014 40%); }
  #bar select, #bar button { background:#1d212a; color:#d8dde6; border:1px solid #2b3140;
         border-radius:4px; padding:4px 8px; font-size:12px; }
  #info { position:absolute; left:12px; top:10px; font-size:12px; color:#8fa3bd;
          background:rgba(14,16,20,.72); padding:6px 10px; border-radius:4px; max-width:70%; }
  #empty { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; color:#5d6b80; }
</style>
<script type="importmap">
{ "imports": {
    "three": "https://unpkg.com/three@0.160.0/build/three.module.js",
    "three/addons/": "https://unpkg.com/three@0.160.0/examples/jsm/"
} }
</script>
</head>
<body>
<div id="app">
  <div id="side">
    <h1 id="title">__TITLE__</h1>
    <input id="q" placeholder="搜索模型（名称/路径）">
    <div id="list"></div>
  </div>
  <div id="main">
    <div id="info">选择一个模型</div>
    <div id="empty">从左侧选择模型</div>
    <div id="bar" style="display:none">
      <span class="tag">动画</span>
      <select id="anims"></select>
      <button id="play">播放</button>
      <button id="stop">停止</button>
      <span class="tag" id="stat"></span>
    </div>
  </div>
</div>
<script id="manifest" type="application/json">__MANIFEST__</script>
<script type="module">
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const M = JSON.parse(document.getElementById('manifest').textContent);
const meshes = M.meshes.filter(m => m.ok !== false);
const anims = M.anims.filter(a => a.ok !== false);

const main = document.getElementById('main');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
main.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15171c);
const camera = new THREE.PerspectiveCamera(38, 1, 0.01, 10000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;

scene.add(new THREE.HemisphereLight(0xdff0ff, 0x30363f, 2.2));
const dir = new THREE.DirectionalLight(0xffffff, 2.0);
dir.position.set(1.2, 2.0, 1.4);
scene.add(dir);
const dir2 = new THREE.DirectionalLight(0xffffff, 0.7);
dir2.position.set(-1.4, 0.6, -1.2);
scene.add(dir2);
const grid = new THREE.GridHelper(10, 20, 0x2a3340, 0x1d232c);
scene.add(grid);

function resize() {
  const w = main.clientWidth, h = main.clientHeight;
  renderer.setSize(w, h, false);
  renderer.domElement.style.width = w + 'px';
  renderer.domElement.style.height = h + 'px';
  camera.aspect = w / Math.max(1, h);
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

const loader = new GLTFLoader();
let current = null, mixer = null, currentName = '';
const cache = new Map();

function dispose(o) {
  o.traverse(n => {
    if (n.geometry) n.geometry.dispose();
    if (n.material) {
      const ms = Array.isArray(n.material) ? n.material : [n.material];
      ms.forEach(m => { for (const k in m) { const v = m[k]; if (v && v.isTexture) v.dispose(); } m.dispose(); });
    }
  });
}

function frame(obj) {
  const box = new THREE.Box3().setFromObject(obj);
  const size = box.getSize(new THREE.Vector3());
  const c = box.getCenter(new THREE.Vector3());
  const d = Math.max(size.x, size.y, size.z) || 1;
  camera.near = d / 500; camera.far = d * 50;
  camera.position.set(c.x + d * 1.1, c.y + d * 0.35, c.z + d * 1.7);
  controls.target.copy(c);
  camera.updateProjectionMatrix();
  controls.update();
  const g = Math.max(0.5, Math.floor(d));
  grid.scale.setScalar(g / 10);
  grid.position.set(c.x, box.min.y, c.z);
}

function setInfo(t) { document.getElementById('info').textContent = t; }

async function loadModel(m) {
  setInfo('加载中 ' + m.out);
  const url = m.out;
  let gltf = cache.get(url);
  if (!gltf) {
    gltf = await loader.loadAsync(url);
    cache.set(url, gltf);
  }
  if (current) { scene.remove(current); dispose(current); }
  current = gltf.scene;
  currentName = m.src;
  scene.add(current);
  frame(current);
  document.getElementById('empty').style.display = 'none';
  document.getElementById('bar').style.display = 'flex';
  fillAnims(m);
  const nTex = (m.tex_mats || 0);
  setInfo(`${m.src}  ·  ${m.verts} 顶点 / ${m.tris} 三角  ·  ${m.bones} 骨骼  ·  贴图 ${nTex}/${m.mats} 材质  ·  ${(m.bytes / 1048576).toFixed(2)} MB`);
  history.replaceState(null, '', '#' + encodeURIComponent(m.src));
}

function fillAnims(m) {
  const sel = document.getElementById('anims');
  sel.innerHTML = '';
  const names = m.compatible_anims || [];
  const pool = anims.filter(a => names.includes(a.name));
  if (!pool.length) {
    sel.innerHTML = '<option>无匹配动画</option>';
    return;
  }
  pool.sort((a, b) => a.name.localeCompare(b.name));
  for (const a of pool) {
    const o = document.createElement('option');
    o.value = a.out; o.textContent = a.name.replace(/\.glb$/, '');
    sel.appendChild(o);
  }
  document.getElementById('stat').textContent = pool.length + ' 个可用';
}

async function playAnim() {
  if (!current) return;
  const url = document.getElementById('anims').value;
  if (!url || url.startsWith('无')) return;
  let g = cache.get(url);
  if (!g) { g = await loader.loadAsync(url); cache.set(url, g); }
  const clip = g.animations && g.animations[0];
  if (!clip) { setInfo('该动画文件无轨道'); return; }
  if (mixer) mixer.stopAllAction();
  mixer = new THREE.AnimationMixer(current);
  const action = mixer.clipAction(clip);
  action.setLoop(THREE.LoopRepeat, Infinity);
  action.play();
  document.getElementById('stat').textContent = clip.name + ' / ' + clip.duration.toFixed(2) + 's';
}

// ---- 列表 ----
const listEl = document.getElementById('list');
meshes.sort((a, b) => a.src.localeCompare(b.src));
function renderList(kw) {
  kw = (kw || '').toLowerCase();
  listEl.innerHTML = '';
  const frag = document.createDocumentFragment();
  for (const m of meshes) {
    if (kw && !(m.src.toLowerCase().includes(kw) || (m.compatible_anims || []).join(' ').toLowerCase().includes(kw))) continue;
    const d = document.createElement('div');
    d.className = 'item' + (m.src === currentName ? ' on' : '');
    const short = m.src.split('/').pop();
    d.innerHTML = short + ' <span class="tag">' + ((m.compatible_anims || []).length) + ' 动画</span>';
    d.title = m.src;
    d.onclick = () => { document.querySelectorAll('.item').forEach(x => x.classList.remove('on')); d.classList.add('on'); loadModel(m); };
    frag.appendChild(d);
  }
  listEl.appendChild(frag);
}
document.getElementById('q').oninput = e => renderList(e.target.value);
document.getElementById('play').onclick = playAnim;
document.getElementById('stop').onclick = () => { if (mixer) mixer.stopAllAction(); };

renderList('');
resize();
const h = decodeURIComponent(location.hash.slice(1));
if (h) { const m = meshes.find(x => x.src === h); if (m) loadModel(m); }

const clock = new THREE.Clock();
function loop() {
  const dt = clock.getDelta();
  if (mixer) mixer.update(dt);
  controls.update();
  renderer.render(scene, camera);
  requestAnimationFrame(loop);
}
loop();
document.getElementById('title').textContent = M.title || '__TITLE__';
</script>
</body>
</html>
"""


def build(manifest_path, out_path, title="Emilia's PLAYROOM · glTF viewer"):
    m = json.load(open(manifest_path))
    m['title'] = title
    data = json.dumps(m, ensure_ascii=False, separators=(',', ':'))
    data = data.replace('</', '<\\/')
    html = HTML.replace('__TITLE__', title).replace('__MANIFEST__', data)
    open(out_path, 'w', encoding='utf-8').write(html)
    return len(html)


if __name__ == '__main__':
    mp = sys.argv[1]
    op = sys.argv[2]
    ti = sys.argv[3] if len(sys.argv) > 3 else "Emilia's PLAYROOM · glTF viewer"
    n = build(mp, op, ti)
    print('viewer ->', op, n, 'bytes')
