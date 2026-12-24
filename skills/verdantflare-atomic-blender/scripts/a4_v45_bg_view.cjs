const fs=require("fs"),path=require("path"),{pathToFileURL}=require("url");
// Run from design root with the v4.5 folder, dataset and optional diagnostic mode.
const root=path.resolve("../verdantflare-app-viewer/frontend"), dir=path.resolve(process.argv[2]);
const dataset=process.argv[3]||"indoor-test", variant=process.argv[4]||"original";
const neutral=/^n[1-9][0-9]*$/.test(dataset);
if(!neutral && !["indoor-test","opaque"].includes(dataset)||!["matched","original","black","white","filter","depth"].includes(variant)) throw Error("Unknown diagnostic");
const dest=path.join(dir,dataset==="indoor-test"?"background":dataset);
fs.mkdirSync(dest,{recursive:true});
(async()=>{
const {build}=await import(pathToFileURL(root+"/node_modules/vite/dist/node/index.js"));
const result=await build({root,configFile:false,logLevel:"error",build:{write:false,lib:{entry:root+"/src/three-spark-renderer.ts",formats:["es"],fileName:"viewer"}}});
const code=[result].flat()[0].output[0].code;
const browser=await require("playwright").chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']});
try{
const p=await browser.newPage({viewport:{width:1280,height:720}});
p.on("pageerror",e=>console.error(e.message));
await p.route("**/*",r=>{
 const file=new URL(r.request().url()).pathname.slice(1);
 if(file==="viewer.js")return r.fulfill({contentType:'text/javascript',body:code});
 if(["scene.glb","scene.spz"].includes(file))return r.fulfill({path:file==='scene.spz'?path.join(dir,dataset,'scene.spz'):path.join(dir,neutral?'neutral':'hd',file)});
 return r.fulfill({contentType:"text/html",body:'<body style="margin:0"><canvas width="1280" height="720"></canvas></body>'})
});
await p.goto('http://localhost/');
await p.evaluate(async()=>{
 const {ThreeSparkViewportRenderer:R}=await import('/viewer.js');
 window.v=new R(document.querySelector("canvas"));await v.init();
 const render=v.webglRenderer.render.bind(v.webglRenderer);
 v.webglRenderer.render=(s,c)=>{
 if(s===v.scene){
 window.hex=s.background.getHexString();
 if(window.mode==='black')s.background.setHex(0);
 if(window.mode==='white')s.background.setHex(0xffffff);
 }
 return render(s,c)
 };
 const read=async n=>(await fetch(n)).arrayBuffer();
 await v.loadScene(await read('scene.glb'),{},[],await read('scene.spz'));
});

if (['filter','depth','matched'].includes(variant)) await p.evaluate((variant)=>{
 const sr=v.sparkRenderer;
 if (variant!=="depth") {
 sr.preBlurAmount=.3;
 sr.blurAmount=0;
 }
 if(variant!=="filter")sr.sortRadial=false;
 if(variant==="matched"){
 sr.maxStdDev=3.33;
 sr.minAlpha=1/255;
 }
},variant);
for(const j of [0,1,2]){
 const m=JSON.parse(fs.readFileSync(path.join(neutral?dest:path.join(dir,'hd'),'frames.json')))[j].world_from_camera;
 for(const mode of [variant]){
 const img=await p.evaluate(async({m,mode})=>{
 window.mode=mode;const a=[3,7,11].map(i=>m[i]),b=[3,7,11].map(i=>m[i]-m[i-1]);
 let prior='',equal=0;
 for(let i=0;i<12;i++){
 v.renderFrame({renderMode:'realistic',near:.05,far:200,cameraPos:a,cameraTarget:b,cameraUp:[m[1],m[5],m[9]],fovYDeg:58.7155,showHelpers:false,indoorTileGrid:false,preset:{id:'default',ambient_intensity:1,key_light_intensity:1}});
 const data=document.querySelector("canvas").toDataURL("image/png");
 equal=data===prior ? equal+1 : 0;
 prior=data;
 if(i>=3 && equal>=2 && !v.sparkRenderer.sorting)return {data,hex:window.hex,frames:i+1};
 await new Promise(r=>setTimeout(r,500))
 }
 throw Error("Unsettled viewport");
 },{m,mode});
 fs.writeFileSync(dest+'/viewer-'+j+'-'+mode+'.png',Buffer.from(img.data.split(',')[1],'base64'));console.log(j,mode,img.hex,img.frames);fs.writeFileSync(dest+"/bg.txt",img.hex)
 }
}
}finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1})
