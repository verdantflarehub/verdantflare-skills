const fs=require('fs'),path=require('path'),{pathToFileURL}=require('url'),crypto=require('crypto');
const root=path.resolve(process.argv[2]),dir=path.resolve(process.argv[3]), dest=path.resolve(process.argv[4]),mode=process.argv[5];
const video=mode==='walk',benchmark=mode==='fps'||mode==='fps-off',probe=['route-off','route-on','extra'].includes(mode),w=video||probe?1280:1920,h=w*9/16;
(async()=>{
const {build}=await import(pathToFileURL(root+"/node_modules/vite/dist/node/index.js"));
const result=await build({root,configFile:false,logLevel:"error",build:{write:false,lib:{entry:root+"/src/three-spark-renderer.ts",formats:["es"],fileName:"viewer"}}});
const code=[result].flat()[0].output[0].code;
const {validateSetManifest}=await import(pathToFileURL(root+"/src/set-package.ts"));
const raw=JSON.parse(fs.readFileSync(path.join(dir,'set.json')));
if(['off','route-off','fps-off','dc'].includes(mode))delete raw.files.find(x=>x.role==='splat').render_options;
const pkg=validateSetManifest(raw);
for(const [file,rec] of Object.entries(pkg.files)){
 const b=fs.readFileSync(path.join(dir,file));
 if(crypto.createHash('sha256').update(b).digest('hex')!==rec.sha256)throw Error(file);
}
fs.mkdirSync(dest,{recursive:true});
const browser=await require("playwright").chromium.launch({channel:'chrome',headless:true,args:['--use-angle=d3d11','--force_high_performance_gpu','--ignore-gpu-blocklist']});
try{
const p=await browser.newPage({viewport:{width:w,height:h}});
p.on("pageerror",e=>console.error(e.message));
await p.route("**/*",r=>{
 const file=new URL(r.request().url()).pathname.slice(1);
 if(file==="viewer.js")return r.fulfill({contentType:'text/javascript',body:code});
 if(["scene.glb","scene.spz"].includes(file))return r.fulfill({path:path.join(dir,file)});
 return r.fulfill({contentType:"text/html",body:'<body style="margin:0"><canvas width="'+w+'" height="'+h+'"></canvas></body>'})
});
await p.goto('http://localhost/');
const opts=await p.evaluate(async pkg=>{
 const {ThreeSparkViewportRenderer:R}=await import('/viewer.js');
 window.v=new R(document.querySelector("canvas"));await v.init('webgl2',pkg.splat.render_options);
 const read=async n=>(await fetch(n)).arrayBuffer();
 await v.loadScene(await read('scene.glb'),{},pkg.cameras,await read('scene.spz'),pkg.splat.transform);
 window.draw=(c)=>v.renderFrame({renderMode:'realistic',near:.05,far:200,cameraPos:c.position,cameraTarget:c.target,cameraUp:c.up||[0,1,0],fovYDeg:c.fov_y_deg||65,showHelpers:false,indoorTileGrid:false,preset:{id:'default',ambient_intensity:1,key_light_intensity:1}});
 const gl=v.webglRenderer.getContext();
 window.flush=()=>gl.readPixels(0,0,1,1,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(4));
 return {...Object.fromEntries(['maxPixelRadius','clipXY','preBlurAmount','blurAmount','sortRadial','maxStdDev','minAlpha'].map(k=>[k,v.sparkRenderer[k]])),device:gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL)};
},pkg);
console.log(mode,opts);
fs.writeFileSync(path.join(dest,mode+'-device.json'),JSON.stringify(opts));
if(!/NVIDIA.*RTX 4070.*D3D11/i.test(opts.device)||/swiftshader|software|llvmpipe/i.test(opts.device))throw Error('Expected RTX 4070 D3D11');
if(benchmark){
 const route=JSON.parse(fs.readFileSync(path.join(dest,'route.json')));
 const stats=await p.evaluate(async route=>{
  const tick=()=>new Promise(r=>requestAnimationFrame(()=>r(performance.now())));
  for(let j=0;j<45;j++){draw(route[0]);await tick()}
  const times=[await tick()];
  for(const c of route){draw(c);times.push(await tick())}
  const intervals=times.slice(1).map((x,i)=>x-times[i]);
  const bins=times.slice(60).map((x,i)=>60000/(x-times[i]));
  return {frames:route.length,fps:route.length*1000/(times.at(-1)-times[0]),min60:Math.min(...bins),worstStart:bins.indexOf(Math.min(...bins)),minFrame:1000/Math.max(...intervals),worstFrame:intervals.indexOf(Math.max(...intervals)),p01:1000/[...intervals].sort((a,b)=>b-a)[Math.floor(intervals.length*.01)],times}
 },route);
 fs.writeFileSync(path.join(dest,'route-fps.json'),JSON.stringify({...opts,...stats,width:w,height:h}));
 console.log(stats.frames,stats.fps,stats.min60,stats.minFrame);
 return
}
if(video) {
 const proof=path.join(dest,'capture.json');
 const id=JSON.stringify({spz:pkg.splat.sha256,options:pkg.splat.render_options,route:crypto.createHash('sha256').update(fs.readFileSync(path.join(dest,'route.json'))).digest('hex')});
 if(fs.existsSync(proof)&&fs.readFileSync(proof,'utf8')!==id)throw Error('Different scene or route; use a new output folder');
 fs.writeFileSync(proof,id);
}
let cams=probe?JSON.parse(fs.readFileSync(path.join(dest,'cameras.json'))).slice(13,42).map(c=>({...JSON.parse(fs.readFileSync(path.join(dest,'route.json')))[c.index],id:c.room})):video?JSON.parse(fs.readFileSync(path.join(dest,'route.json'))):pkg.cameras;
if(mode==='extra'){
 const route=JSON.parse(fs.readFileSync(path.join(dest,'route.json')));
 cams=[162,166,262,266,270,274,278,280,378,539].map(i=>({...route[i],id:String(i)}));
}
if(Number(process.argv[6]))cams=cams.slice(0,+process.argv[6]);
for(const [j,c] of cams.entries()){
 const target=path.join(dest,video?'walk-'+String(j).padStart(4,'0')+'.jpg':mode+'-'+c.id+'.png');
 if(video&&fs.existsSync(target))continue;
 const img=await p.evaluate(async({c,video})=>{
 if(video){
  const camera=v.perspCamera;
  camera.fov=c.fov_y_deg||65;
  camera.aspect=16/9;
  camera.near=.05;
  camera.far=200;
  camera.position.set(...c.position);
  camera.up.set(0,1,0);
  camera.lookAt(...c.target);
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld();
  await v.sparkRenderer.update({scene:v.scene,camera});
  for(let k=0;k<250 && v.sparkRenderer.sorting;k++)await new Promise(r=>setTimeout(r,12));
 }
 let prior='';
 for(let i=0;i<14;i++){
 draw(c);
 const data=document.querySelector("canvas").toDataURL(video?'image/jpeg':'image/png',.96);
 if(!v.sparkRenderer.sorting && ((video&&i>=1) || (i>=2&&data===prior)))return data;
 prior=data;
 await new Promise(r=>setTimeout(r,video?30:240));
 }
 throw Error("Unsettled viewport");
 },{c,video});
 fs.writeFileSync(target,Buffer.from(img.split(',')[1],'base64'));
 if(!video||j%10===0)console.log(mode,j,new Date().toISOString());
}
if(!video&&process.argv.includes('--timed')){
const perf=await p.evaluate(async c=>{
 const times=[];
 for(let i=0;i<15;i++){
 await new Promise(requestAnimationFrame);
 draw({...c,position:[c.position[0]+i*.009,c.position[1],c.position[2]]});
 flush();times.push(performance.now());
 }
 return {fps:12000/(times[14]-times[2]),times};
},pkg.cameras[1]);
fs.writeFileSync(path.join(dest,mode+'-fps.json'),JSON.stringify({...opts,...perf,width:w,height:h}));
console.log(mode,perf.fps)
}
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
