const fs=require('fs'),path=require('path'),{pathToFileURL}=require('url');
// node indoor_cover.cjs <Vite project with three> <self-contained GLB> <output dir> [cut height above floor, m]
// Requires Playwright and installed Chrome. Writes a new thumbnail.png without changing the GLB.
if(process.argv.length<5)throw Error('Expected Vite root, GLB and output directory');
const cut=Number(process.argv[5]??2.3);
if(!Number.isFinite(cut)||cut<=0)throw Error('Invalid cut height');
const root=path.resolve(process.argv[2]),glb=path.resolve(process.argv[3]),out=path.resolve(process.argv[4]);
fs.mkdirSync(out,{recursive:true});
const entry=path.join(root,'src','__cover_virtual.ts');
(async()=>{
const {build}=await import(pathToFileURL(root+"/node_modules/vite/dist/node/index.js"));
const src=`export * as T from 'three';export {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js';export {RoomEnvironment} from 'three/examples/jsm/environments/RoomEnvironment.js'`;
const r=await build({root,configFile:false,logLevel:'error',plugins:[{name:'v',enforce:'pre',resolveId:i=>i.includes('__cover_virtual')?entry:null,load:i=>i.includes('__cover_virtual')?src:null}],build:{write:false,lib:{entry,formats:['es'],fileName:'v'}}});
const code=[r].flat()[0].output[0].code;
const b=await require('playwright').chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--force_high_performance_gpu','--ignore-gpu-blocklist']});
try{const p=await b.newPage({viewport:{width:1920,height:1440}});p.on('pageerror',e=>console.error(e.message));
await p.route('**/*',q=>{const f=new URL(q.request().url()).pathname;if(f==='/v.js')return q.fulfill({contentType:'text/javascript',body:code});if(f==='/s.glb')return q.fulfill({path:glb});q.fulfill({contentType:'text/html',body:'<body style="margin:0"><canvas width=1920 height=1440></canvas>'})});
await p.goto('http://localhost/');
{
const u=await p.evaluate(async({cut})=>{
const {T,GLTFLoader,RoomEnvironment}=await import('/v.js');
const c=document.querySelector('canvas');const R=window.R||(window.R=new T.WebGLRenderer({canvas:c,antialias:true,preserveDrawingBuffer:true}));
R.setSize(1920,1440,false);R.shadowMap.enabled=true;R.shadowMap.type=T.PCFSoftShadowMap;R.toneMapping=T.AgXToneMapping;R.toneMappingExposure=1.25;
const S=new T.Scene();S.background=new T.Color('#e9e7e3');
S.environment=new T.PMREMGenerator(R).fromScene(new RoomEnvironment(),.04).texture;S.environmentIntensity=.55;

const g=(await new GLTFLoader().loadAsync('/s.glb')).scene;S.add(g);
const bounds=new T.Box3().setFromObject(g),center=bounds.getCenter(new T.Vector3());
if(bounds.isEmpty())throw Error('Empty GLB');
const span=bounds.getSize(new T.Vector3()),scale=Math.max(span.x,span.z)/11.2;
const target=new T.Vector3(center.x,bounds.min.y+.2*scale,center.z);
R.clippingPlanes=[new T.Plane(new T.Vector3(0,-1,0),bounds.min.y+cut)];
const add=[];g.traverse(o=>{if(!o.isMesh)return;const n=o.material.name;if(/ceiling|天花/i.test(n)){o.visible=false;return}
o.material.lightMap=null;o.castShadow=!/glass|玻璃/i.test(n);o.receiveShadow=true;o.material.clipShadows=false;
if(/wall|墙|V4_upper|V4_steel/i.test(n)){o.material.side=T.FrontSide;o.material.shadowSide=T.DoubleSide;const m=new T.Mesh(o.geometry,new T.MeshBasicMaterial({color:/wall|墙/i.test(n)?'#4a4744':'#8d8a86',side:T.BackSide,toneMapped:false,polygonOffset:true,polygonOffsetFactor:.2,polygonOffsetUnits:8}));add.push([o,m])}});
for(const[o,m]of add)o.add(m);
const L=new T.DirectionalLight('#fff4e6',2.6);L.position.copy(target).addScaledVector(new T.Vector3(-4.6,16,-7.75),scale);L.target.position.copy(target);S.add(L,L.target);L.castShadow=true;L.shadow.mapSize.set(4096,4096);Object.assign(L.shadow.camera,{left:-9*scale,right:9*scale,top:9*scale,bottom:-9*scale,near:.01,far:35*scale});L.shadow.bias=-.0004;L.shadow.normalBias=.02;L.shadow.radius=5;
const C=new T.PerspectiveCamera(25.5,4/3,.01,150*scale);
const axis=new T.Vector3(8,20.8,16.45).normalize();
C.position.copy(target).add(axis);C.lookAt(target);
const inv=C.quaternion.clone().invert(),tan=Math.tan(C.fov*Math.PI/360);
let distance=0;
for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,Math.min(bounds.max.y,bounds.min.y+cut)])for(const z of [bounds.min.z,bounds.max.z]){
 const v=new T.Vector3(x,y,z).sub(target).applyQuaternion(inv);
 distance=Math.max(distance,v.z+1.08*Math.max(Math.abs(v.x)/C.aspect,Math.abs(v.y))/tan);
}
C.position.copy(target).addScaledVector(axis,distance);
R.render(S,C);return c.toDataURL('image/png')},{cut});
fs.writeFileSync(path.join(out,'thumbnail.png'),Buffer.from(u.split(',')[1],'base64'),{flag:'wx'})}
}finally{await b.close()}})().catch(e=>{console.error(e);process.exit(1)})
