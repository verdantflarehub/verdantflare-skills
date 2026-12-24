const fs=require("fs"),path=require("path"),{pathToFileURL}=require("url");
const root=path.resolve(process.argv[3]), dir=path.resolve(process.argv[2]);
(async()=>{
const {build}=await import(pathToFileURL(root+"/node_modules/vite/dist/node/index.js"));
const result=await build({root,configFile:false,logLevel:"error",build:{write:false,lib:{entry:root+"/src/three-spark-renderer.ts",formats:["es"],fileName:"viewer"}}});
const code=[result].flat()[0].output[0].code;
const original=process.argv.includes("--original");
const browser=await require("playwright").chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']});
try{
const p=await browser.newPage({viewport:{width:1280,height:720}});
p.on("pageerror",e=>console.error(e.message));
await p.route("**/*",r=>{
 const file=new URL(r.request().url()).pathname.slice(1);
 if(file==="viewer.js")return r.fulfill({contentType:'text/javascript',body:code});
 if(["scene.glb","scene.spz"].includes(file))return r.fulfill({path:file==='scene.spz'&&!original?dir+'/hd/dc-test.spz':dir+'/hd/'+file});
 return r.fulfill({contentType:"text/html",body:'<body style="margin:0"><canvas width="1280" height="720"></canvas></body>'})
});
await p.goto('http://localhost/');
await p.evaluate(async()=>{
 const {ThreeSparkViewportRenderer:R}=await import('/viewer.js');
 window.v=new R(document.querySelector("canvas"));await v.init();
 const read=async n=>(await fetch(n)).arrayBuffer();
 await v.loadScene(await read('scene.glb'),{},[],await read('scene.spz'));
});
for(const j of [0,1,2]){
 const m=JSON.parse(fs.readFileSync(dir+'/hd/frames.json'))[j].world_from_camera;
 for(const mode of (original?['realistic']:['realistic','overlay'])){
 const img=await p.evaluate(async({m,mode})=>{
 const a=[3,7,11].map(i=>m[i]),b=[3,7,11].map(i=>m[i]-m[i-1]);
 for(let i=0;i<3;i++){
 v.renderFrame({renderMode:mode,near:.05,far:200,cameraPos:a,cameraTarget:b,cameraUp:[m[1],m[5],m[9]],fovYDeg:58.7155,showHelpers:false,indoorTileGrid:false,preset:{id:'default',ambient_intensity:1,key_light_intensity:1}});
 if(i===2)return document.querySelector("canvas").toDataURL("image/jpeg",.95);await new Promise(r=>setTimeout(r,500))}
 },{m,mode});
 fs.writeFileSync(dir+'/review/hd-'+(original?'original-':'')+j+'-'+mode+'.jpg',Buffer.from(img.split(',')[1],'base64'));console.log(j,mode)
 }
}
}finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1})
