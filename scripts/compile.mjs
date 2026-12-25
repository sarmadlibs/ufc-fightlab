import fs from 'node:fs'
import z from 'node:zlib'
let read=f=>fs.readFileSync(f,'utf8')
let out=''
for(let [fname,keys] of [['team-feeds.mjs','teamBoard,teamGame,teamSeed'],['players-feed.mjs','sportDirectory,sportTeam,sportPlayer,sportNews,sportSearch'],['solo-feed.mjs','soloBoard,soloPlayer'],['prop-feeds.mjs','propFeed'],['news.mjs','fetchNews'],['markets.mjs','fetchMarkets'],['books.mjs','fetchBooks'],['dk-props.mjs','fetchDKProps'],['results.mjs','recentResults'],['roster.mjs','fetchRoster,fetchSources'],['moves.mjs','updateMoves'],['watch.mjs','getRoster'],['watchMerge.mjs','mergeRoster'],['sherdog.mjs','sherdogHistory'],['matrix.js','updateMatrix,matrixHistory'],['update.mjs','updateHistory']]){
 out+='const {'+keys+'}=(()=>{\n'+read('src/'+fname).replace(/^export /gm,'')+'\nreturn {'+keys+'}})();\n'
}
out+=read('src/money-math.js')+';\n'+read('src/book-history.js')+';\n'+read('src/scanner.js')+';\n'
const leagues=read('src/leagues.json')
out+='const sportLeagues='+leagues+';\n'
let files={}
for(const name of ['team','players','solo']){
 const groups=JSON.parse(read('src/'+name+'-seed.json'))
 for(const [id,value] of Object.entries(groups)){
  files[name+'-seed/'+id]=z.gzipSync(JSON.stringify(value),{level:9}).toString('base64')
 }
}
for(let p of fs.readdirSync('assets',{recursive:true}))if(fs.statSync('assets/'+p).isFile()){
 files['/'+p]=fs.readFileSync('assets/'+p).toString('base64')
}
for(let name of ['news','history','rounds','pro','matrix','rosterSources','watch','roster','moves','sherdog']) files[name]=z.gzipSync(read('src/'+name+'.json'),{level:9}).toString('base64')
out+='const lookup='+JSON.stringify(Object.fromEntries(['extra','uids','direct'].map(k=>[k,JSON.parse(read('src/'+k+'.json'))])))+',sdUrls='+JSON.stringify(JSON.parse(read('src/extras.json')).sdLinks)+';\n'
out+='const files='+JSON.stringify(files)+',seed='+read('src/seed.json')+';\n'
const scales=JSON.parse(read('src/weighins.json'))
const urls=[...new Set(Object.values(scales).map(r=>r[2]))]
for(const w of Object.values(scales))w[2]=urls.indexOf(w[2])
const compact='(()=>{const list='+JSON.stringify(urls)+',rows='+JSON.stringify(scales)+';for(const w of Object.values(rows))w[2]=list[w[2]];return rows})()'
const content={'/feed.json': read('src/feed.json'),'/':read('src/index.html'),'/main.css':read('src/main.css')+'\n'+read('src/paths.css')+'\n'+['weight','reserves','replay','news','movement','daily','ideas','arena','editorial','markets-ui','fighter-ui','optimizer','outcome-grid','dk-cards','slips','conformal'].map(n=>read('src/'+n+'.css')).join('\n'),'/app.js':'"use strict";\nconst priceSnapshots='+read('src/price-snapshots.json')+',lineArchive='+read('src/line-archive.json')+',roundFit='+read('src/round-fit.json')+',replayData='+read('src/replay.json')+',scaleLedger='+compact+',weights='+read('src/weights.json')+';\n'+ 'const extras='+read('src/extras.json')+';const parseTapology=(()=>{'+read('src/import.mjs').replace(/^export /gm,'')+';return parseTapology})();\n'+['model','weight','endurance','trends','app','directory','analysis','weight-ui','theory','reserves','replay','round-data','paths','profiles','proview','recaps','recent-form','bets','ideas','profit','settlements','value-screen','money-math','book-history','outcome-grid','tickets','optimizer','conformal','dk-model','slips','dk-cards','engine-feed','engine','daily','movement','news-ui','audit','visuals','boot'].map(n=>read('src/'+n+'.js')).join('\n;\n')}
content['/main.css']+='\n'+['sports','venue-art','studio','chart-finish','weather','help','engine'].map(k=>read('src/'+k+'.css')).join('\n')
content['/app.js']=content['/app.js'].replace('let sessionTimer',()=>(
 'const sportLeagues='+leagues+';\n'+read('src/venue-art.js')+'\n;'+read('src/studio.js')+'\n;'+read('src/weather-venues.js')+';\n'+read('src/weather-model.js')+';\n'+read('src/sport-model.js')+'\n;'+read('src/sports.js').replace('/* WEATHER */',()=>read('src/weather-ui.js')).replace('/* DETAILS */',()=>read('src/sport-detail.js')).replace('/* WAGER */',()=>read('src/sport-wager.js'))+';\n'+['core','betting','mma','sports','weather','ui'].map(n=>read('src/help-'+n+'.js')).join('\n;\n')+';\nlet sessionTimer'
))
fs.mkdirSync('dist/server',{recursive:true})
const dashboard=read('src/weather-venues.js')+';\n'+read('worker/weather.js')+';\n'+read('worker/sports.js')+';\n'+read('worker/index.js')
if(!dashboard.includes('export default {async fetch'))throw Error('Unexpected dashboard entry')
fs.writeFileSync('dist/server/index.js',out+'const web='+JSON.stringify(content)+';\n'+
 dashboard.replace('export default {async fetch','const dashboard={async fetch')+
 '\n;const lockPage='+JSON.stringify(read('worker/lock.html'))+';\n'+read('worker/gate.js'))
console.log('worker bytes:',fs.statSync('dist/server/index.js').size)
