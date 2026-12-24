const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')

async function extract(dir) {
  const browser = await chromium.launch({channel:'chrome',headless:true})
  try {
    const page = await browser.newPage()
    const data = (filename, mime) => 'data:image/'+mime+';base64,'+fs.readFileSync(path.join(dir,filename)).toString('base64')
    const inputs = [
      data('hd/hd00.png','png'),
      data('review/hd-original-0-realistic.jpg','jpeg'),
      data('review/hd-0-realistic.jpg','jpeg')
    ]
    const images = await page.evaluate(async urls => {
      const refs = await Promise.all(urls.map(async src => {
        const img = new Image()
        img.src = src
        await img.decode()
        if (img.width!==1280 || img.height!==720) throw Error('Expected 720p')
        return img
      }))
      const samples = {}
      for(const [name,x,y,w,h] of [
        ['floor',444,403,340,285],['socket',1080,490,200,202],
        ['vent',851,54,182,134],['fridge',405,109,252,252]
      ]) {
        const canvas = document.createElement('canvas')
        canvas.width = 3*w+8
        canvas.height = h
        const ctx=canvas.getContext('2d')
        ctx.imageSmoothingEnabled = false
        refs.forEach((img,i)=>ctx.drawImage(img,x,y,w,h,i*(w+4),0,w,h))
        samples[name]=canvas.toDataURL('image/jpeg',1).split(',')[1]
      }
      return samples
    },inputs)
    for(const [key,bytes] of Object.entries(images)) {
      fs.writeFileSync(path.join(dir,'review','hd-100-'+key+'.jpg'),Buffer.from(bytes,'base64'))
    }
  } finally {
    await browser.close()
  }
}
extract(process.argv[2]).catch(e=>{console.error(e.message);process.exitCode=1})
