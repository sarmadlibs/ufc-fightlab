// Engine — the paper-trading engine's section inside FightLab.
//
// The engine (engine/feed.py, running server-side in the daily cycle)
// locks paper picks in an immutable ledger, runs its own Monte Carlo
// on the locked set, and enriches each pick with Groq (a one-line why
// and a news/injury flag). All of that is cached into feed.json; this
// page fetches feed.json — or the baked snapshot in engine-feed.js —
// and calls nothing itself. No odds calls, no Groq calls, no keys
// exist in the browser. Pool mode below is the only in-page
// simulation, and it is a what-if on the engine's published set,
// alongside (never replacing) the Theoretical fights fight sim.
//
// Rendering reuses the app's own anatomy: DK ticket cards (same
// classes as dk-cards.js), My bets tiles, Model report panels. Dates
// and stamps come from the feed, never from constants here.
const Engine=(()=>{
 let feed=null,loading=false
 const pool={size:1000,trials:10000,results:null,lastRun:null,selected:null,
  people:[{name:'Sarosh',amount:250},{name:'Zad',amount:250},
          {name:'Ben',amount:250},{name:'Sarmad',amount:250}]}
 const sd=v=>v==null?'—':(v>0?'+':'')+dollars(v)
 const cap=s=>s?s[0].toUpperCase()+s.slice(1):''
 const meta=(label,val,cl='')=>'<span><small>'+esc(label)+'</small><b class="'+cl+'">'+esc(val)+'</b></span>'
 const bigStat=(label,val,cl='',sub='')=>'<div class="eng-bigstat"><small>'+esc(label)+'</small><strong class="'+cl+'">'+esc(val)+'</strong>'+(sub?'<span>'+esc(sub)+'</span>':'')+'</div>'
 const initials=n=>String(n||'').split(' ').map(x=>x[0]).slice(0,2).join('')
 const info=(key,label)=>' <button type="button" class="fh-info" aria-label="Explain '+esc(label)+'" onclick="Engine.explain(\''+key+'\')">i</button>'
 const legRow=(name,other,oddsAm)=>'<div class="dk-leg"><span class="avatar"><span>'+esc(initials(name))+'</span></span><div><b>'+esc(name)+'</b><small>Moneyline · vs '+esc(other||'')+'</small></div><strong>'+(oddsAm?am(oddsAm):'—')+'</strong></div>'

 // -- feed loading ---------------------------------------------------
 async function load(){
  if(feed||loading)return
  loading=true
  for(const url of ['/feed.json','feed.json']){
   try{const r=await fetch(url,{cache:'no-store'});if(r.ok){feed=await r.json();break}}catch(e){}
  }
  if(!feed&&typeof ENGINE_FEED_SNAPSHOT!=='undefined')feed=ENGINE_FEED_SNAPSHOT
  loading=false
  if(active==='engine')render()
 }
 function mount(){load();syncShares()}

 // -- model panel verdict (feed panel block; absent on older feeds) --
 function panelNote(p){
  const pan=p.panel;if(!pan||!pan.verdict)return ''
  const say={lock:'the models agree',cap:'the models disagree — the panel stakes its most skeptical price',reject:'the models disagree — the panel would pass',pass:'below the panel bar'}[pan.verdict]||''
  return '<div class="dk-note">Panel · '+esc(cap(pan.verdict))+(say?' — '+esc(say):'')+(pan.spread==null?'':' · Spread '+(pan.spread*100).toFixed(1)+' pts')+'</div>'
 }
 function panelRows(p){
  const pan=p.panel;if(!pan||!pan.verdict)return ''
  let out=kv('Panel verdict',esc(cap(pan.verdict)))+(pan.spread==null?'':kv('Panel spread',(pan.spread*100).toFixed(1)+' pts'))
  if(pan.models)for(const k of ['champion','challenger','logistic'])if(pan.models[k]!=null)out+=kv('Panel · '+cap(k),pct(pan.models[k]))
  return out
 }

 // -- hero: today's top bets as a landing hero (fork change: a real
 // hero, not a data panel — a one-line summary, one spotlight bet,
 // the rest as a ranked one-line digest; the full tickets live
 // further down the view in ticketsPanel) --
 const epct=x=>x==null?'—':(x>0?'+':'')+N(x*100,1)+'%'
 function verdictBadge(p){
  const pan=p.panel;if(!pan||!pan.verdict)return ''
  const label={lock:'Panel · Lock',cap:'Panel · Cap',reject:'Panel · Reject',pass:'Panel · Pass'}[pan.verdict]||('Panel · '+cap(pan.verdict))
  return '<span class="eng-badge eng-badge-'+esc(pan.verdict)+'">'+esc(label)+'</span>'
 }
 function heroBlock(){
  const ranked=rankedPicks()
  if(!ranked.length)return panel('Top bets',note('No open engine picks right now.'))
  const top=ranked[0],s=feed.simulation
  const summary='<div class="eng-summary"><b>'+num(ranked.length)+' picks</b><span class="eng-dot">·</span>Top edge <b class="green">'+epct(top.edge)+'</b>'
   +(s?'<span class="eng-dot">·</span><b>'+pct(s.p_profit,0)+'</b> profit chance':'')+'</div>'
  const spot='<article class="eng-spot">'
   +'<div class="eng-spot-top"><span class="eng-rank">#1 · Top bet</span>'+verdictBadge(top)+'</div>'
   +'<div class="eng-spot-names"><strong>'+esc(top.selection)+'</strong><span>vs '+esc(top.opponent||'')+' · '+esc(top.lane_label||cap(top.lane||''))+'</span></div>'
   +'<div class="eng-spot-nums">'
   +'<div><small>Odds</small><b class="eng-odds-big">'+am(top.odds_american)+'</b></div>'
   +'<div><small>Edge</small><b class="eng-edge-big">'+epct(top.edge)+'</b></div>'
   +'<div><small>Stake</small><b>'+dollars(top.stake)+'</b></div>'
   +'</div>'
   +'<div class="eng-spot-line">Model '+pct(top.model_prob)+' vs market '+pct(top.market_prob)+' · Win net <b class="green">'+dollars(top.win_net)+'</b></div>'
   +'</article>'
  const rows=ranked.slice(1).map((p,i)=>'<div class="eng-drow"><span class="eng-drank">'+(i+2)+'</span><span class="eng-dname">'+esc(p.selection)+'</span><span class="eng-dodds">'+am(p.odds_american)+'</span><span class="eng-dedge">'+epct(p.edge)+'</span><span class="eng-dstake">'+dollars(p.stake)+'</span></div>').join('')
  const passLine=feed.passes.length?'<div class="eng-passes">Waiting on price: '+feed.passes.map(p=>'<b>'+esc(String(p.selection).split(' ').slice(-1)[0])+' '+am(p.target_american)+'</b>').join(' · ')+'</div>':''
  return '<section class="eng-hero2">'
   +'<div class="eng-eyebrow"><span>Today’s top bets</span><span class="eng-hdate">'+esc(when(feed.generated_at,'full'))+'</span></div>'
   +summary+spot
   +(rows?'<div class="eng-digest">'+rows+'</div>':'')
   +passLine
   +'</section>'
 }

 // -- tickets (his DK anatomy, fed by the ledger) --------------------
 function pickTicket(p){
  const d=p.odds_decimal,stress=Math.max(0,p.model_prob-.05),roi=p.model_prob*d-1
  const groq=(p.why?'<p>'+esc(p.why)+'</p>':'')+(p.news_flag?'<p class="red">News check · '+esc(p.news_flag)+'</p>':'')
  return '<article class="dk-ticket dk-chosen">'
  +'<div class="dk-row"><span class="dk-eyebrow">Moneyline · Entered '+am(p.odds_american)+'</span><span class="dk-decision green">Plan stake '+dollars(p.stake)+'</span></div>'
  +legRow(p.selection,p.opponent,p.odds_american)
  +'<div class="dk-stats">'+meta('Hit chance',pct(p.model_prob))+meta('Est. ROI',pct(roi),roi>0?'green':'red')+meta('Win net',dollars(p.win_net),'green')+'</div>'
  +'<div class="dk-scale" aria-hidden="true"><i style="width:'+(p.model_prob*100)+'%"></i><b style="left:'+(100/d)+'%"></b></div>'
  +'<div class="dk-note">Stress '+pct(stress)+' · Break-even '+pct(1/d)+'</div>'
  +panelNote(p)
  +'<details data-ticket="engine-'+p.pick_id+'"><summary>How this was priced</summary>'
  +groq
  +kv('Engine model',pct(p.model_prob))+kv('Market, no vig',pct(p.market_prob))+kv('Edge',pp(p.edge))+kv('After stress',pct(stress))
  +(p.confidence==null?'':kv('Confidence',p.confidence+' / 100'))+panelRows(p)+kv('Segment',esc(cap(p.segment||'')))+kv('Model version',esc(p.model_version))
  +kv('Priced',esc(when(p.priced_at,'stamp'))+' ET · DraftKings')
  +'<p>Locked in the paper ledger before the event. Locked picks are immutable — the engine cannot edit or delete a loser after the fact.</p></details></article>'
 }
 function passTicket(p){
  const d=p.odds_decimal,stress=Math.max(0,p.model_prob-.05)
  return '<article class="dk-ticket">'
  +'<div class="dk-row"><span class="dk-eyebrow">Moneyline · DK '+am(p.odds_american)+'</span><span class="dk-decision">Watch for a price</span></div>'
  +legRow(p.selection,p.opponent,p.odds_american)
  +'<div class="dk-stats">'+meta('Hit chance',pct(p.model_prob))+meta('Current odds',am(p.odds_american))+meta('Target odds',p.target_american?am(p.target_american):'—')+'</div>'
  +'<div class="dk-scale" aria-hidden="true"><i style="width:'+(p.model_prob*100)+'%"></i><b style="left:'+(100/d)+'%"></b></div>'
  +'<div class="dk-note">Stress '+pct(stress)+' · Target before rounding</div>'
  +'<details data-ticket="engine-pass-'+esc(p.event_id)+'"><summary>How this was priced</summary>'
  +kv('Engine model',pct(p.model_prob))+kv('Market, no vig',pct(p.market_prob))+kv('Edge',pp(p.edge))+kv('After stress',pct(stress))+kv('Target after stress',p.target_american?am(p.target_american):'—')
  +'<p>'+esc(p.reason)+'. The engine bets this only at '+am(p.target_american)+' or better — the whole price where the stressed chance clears break-even with the 4% edge the runner requires.</p></details></article>'
 }

 // -- the full tickets, further down the view (fork change: the hero
 // above is the digest of this same set; this panel is the detail —
 // pricing disclosures, per-model panel rows, stress tests) --
 function ticketsPanel(){
  const ranked=rankedPicks()
  let body='<div class="dk"><div class="dk-grid">'
   +(ranked.length?ranked.map(pickTicket).join(''):note('No open engine picks right now.'))
   +'</div></div>'
  if(feed.passes.length)body+='<div class="eyebrow eng-hero-sub">Target prices · engine passes</div>'
   +'<div class="dk"><div class="dk-grid">'+feed.passes.map(passTicket).join('')+'</div></div>'
  body+=note('Every locked pick as its full ticket, ranked by edge — how it was priced, the model panel’s verdict and the stress test. Passes sit beneath at the target price that would change the engine’s mind.')
  return panel('Full tickets'+info('panel','model panel'),body)
 }

 // -- panels -----------------------------------------------------------
 function simPanel(){
  const s=feed.simulation
  if(!s)return ''
  return panel('Engine simulation'+info('sim','engine simulation'),
   '<div class="tiles">'
   +tile('Median ending',dollars(s.median_ending),s.median_ending>=s.starting_bankroll?'green':'red')
   +tile('Mean ending',dollars(s.mean_ending))
   +tile('Band · 5th–95th',dollars(s.p5_ending)+' – '+dollars(s.p95_ending))
   +tile('Profit chance',pct(s.p_profit),'green')+'</div>'
   +kv('Simulations',num(s.sims)+' runs · '+num(s.n_picks)+' locked picks · seed '+s.seed)
   +kv('Ruin chance',pct(s.p_ruin))
   +kv('Worst / best run',dollars(s.min_ending)+' / '+dollars(s.max_ending))
   +kv('Computed','Server-side by the engine · '+esc(when(s.run_at,'stamp'))+' ET')
   +note('The engine runs this Monte Carlo on its locked picks during the daily cycle, on the server — these are the engine’s numbers, not a browser estimate. Each run settles every pick on the model’s own probability. It shows what the probabilities imply, not whether they are right; the gate below is the judge of that.'))
 }
 function gatePanel(){
  const g=feed.gate
  return panel('The gate'+info('gate','the gate'),
   '<div class="tiles">'
   +tile('Gate status',esc(g.status),g.status==='READY'?'green':'red')
   +tile('Settled bets',num(g.settled)+' / '+num(g.needed))
   +tile('Criteria failing',num(g.failing.length))
   +tile('Open picks',num(feed.picks.length))+'</div>'
   +grid(['Check','Status','Now'],g.criteria.map(c=>[esc(c.name),c.ok?'<span class="green">Pass</span>':'<span class="red">Not yet</span>',esc(c.detail)]))
   +note('The engine stays on paper until every check passes on '+num(g.needed)+' settled bets. No manual override exists in the engine — a lane earns real-money consideration, it is never granted it.'))
 }
 function trainingPanel(){
  const t=feed.training,m=t.mma
  const rows=(t.leagues||[]).map(l=>'<tr><td>'+esc(l.label)+'</td><td>'+(l.benched?'<span class="red">Training only</span>':'<span class="green">Paper lane ready</span>')+'</td><td>'+(l.games_counted==null?'—':num(l.games_counted))+'</td><td>'+pct(l.accuracy)+'</td><td>'+(l.brier==null?'—':N(l.brier,3))+'</td><td>'+(l.calibration_error==null?'—':N(l.calibration_error*100,1)+' pts')+'</td></tr>').join('')
  return panel('Training report',
   (m?kv('MMA · model',esc(m.model_version||''))+kv('MMA · training bets',num(m.bets_locked||0)+' locked · '+num(m.wins||0)+' won')+kv('MMA · training ROI',pct(m.roi))+kv('MMA · Brier, model vs market',N(m.brier_model,3)+' / '+N(m.brier_market,3)):'')
   +'<div class="tablewrap"><table><thead><tr><th>Sport</th><th>Status</th><th>Counted</th><th>Accuracy</th><th>Brier</th><th>Cal. error</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
   +(t.soccer?'<div class="caution">'+esc(t.soccer.note)+'</div>':'')
   +note('Training is walk-forward replay on historical data — no future results leak into a price. A sport with no historical odds reports accuracy only; its market test is the live paper lane itself.'))
 }
 function movePanel(){
  const rows=[...feed.picks,...feed.passes].filter(p=>p.movement)
  if(!rows.length)return ''
  return panel('Odds movement · engine fights',
   grid(['Fight','Open','Last','Move','High','Low'],rows.map(p=>[esc(p.selection),am(p.movement.open_american),am(p.movement.last_american),'<span class="'+color(p.movement.move_american)+'">'+(p.movement.move_american>0?'+':'')+p.movement.move_american+'</span>',am(p.movement.high_american),am(p.movement.low_american)]))
   +note('From the engine’s own odds snapshots, taken every cycle. Prices are DraftKings via the provider chain.'))
 }
 function lanesPanel(){
  const lanes=feed.bankroll.lanes||[]
  if(lanes.length<2)return ''
  return panel('Lanes',grid(['Lane','Bankroll','Staked (open)','Settled','Free'],
   lanes.map(l=>[esc(l.label),dollars(l.current),dollars(l.staked_open),num(l.settled_bets)+' · '+sd(l.settled_profit),dollars(l.free)]))
   +note('Every lane starts at $1,000 paper and faces the same gate. Lanes are comparable because the rules never change between them.'))
 }

 // -- pool mode (bankroll-level what-if; the fight sim is untouched) --
 function poolSize(n){pool.size=+n||0;pool.people.forEach(p=>p.amount=Math.round(pool.size/4*100)/100);pool.results=null;render()}
 function poolCustom(v){poolSize(+v||0)}
 function poolTrials(v){pool.trials=+v||10000;pool.results=null;const o=el('poolOut');if(o)o.innerHTML=note('Settings changed — run the simulation again.')}
 function poolName(i,v){pool.people[i].name=v}
 function poolAmount(i,v){pool.people[i].amount=+v||0;pool.results=null;syncShares();const o=el('poolOut');if(o&&pool.lastRun)o.innerHTML=note('Amounts changed — run the simulation again.')}
 function syncShares(){
  const total=pool.people.reduce((a,p)=>a+(+p.amount||0),0)
  pool.people.forEach((p,i)=>{const s=el('engShare'+i);if(s)s.textContent=(total>0?((+p.amount||0)/total*100).toFixed(1):'0.0')+'% · '+((+p.amount||0)/100).toFixed(2).replace(/\.?0+$/,'')+' units'})
 }
 const segRank=p=>p.segment==='favorite'?0:p.segment==='underdog'?1:2
 const rankedPicks=()=>[...feed.picks].sort((a,b)=>(b.edge-a.edge)||(segRank(a)-segRank(b)))
 const selPicks=()=>!feed?[]:pool.selected?feed.picks.filter(p=>pool.selected.includes(p.pick_id)):[...feed.picks]
 function pickTop(){
  if(!feed||!feed.picks.length){
   const o=el('poolOut')
   if(o)o.innerHTML=note('No qualifying engine picks right now — the engine has no locked pick with an edge worth staking, so there is nothing to simulate. The set appears here after the next cycle locks picks.')
   return
  }
  // The engine's best current set across every lane: the locked picks
  // (passes and target prices are never included), ranked by edge,
  // favorites ahead of underdogs at equal edge — the order the training
  // evidence supports. Stakes follow the engine's own staking rules at
  // the pool size, via runPool's scaling.
  pool.selected=rankedPicks().map(p=>p.pick_id)
  pool.results=null
  render()
  runPool()
  const out=el('poolOut');if(out&&out.scrollIntoView)out.scrollIntoView({block:'center'})
 }
 function poolToggle(id){
  const cur=pool.selected?[...pool.selected]:feed.picks.map(p=>p.pick_id)
  const i=cur.indexOf(id)
  if(i>=0)cur.splice(i,1);else cur.push(id)
  pool.selected=cur;pool.results=null
  const had=pool.lastRun;pool.lastRun=null
  render()
  if(had){const o=el('poolOut');if(o)o.innerHTML=note('Selection changed — run the simulation again.')}
 }
 function poolSetRows(){
  if(!feed||!feed.picks.length)return ''
  const rows=rankedPicks().map(p=>{
   const on=!pool.selected||pool.selected.includes(p.pick_id)
   return '<div class="dk-leg eng-pickrow'+(on?'':' eng-off')+'"><span class="avatar"><span>'+esc(initials(p.selection))+'</span></span><div><b>'+esc(p.selection)+'</b><small>Moneyline · vs '+esc(p.opponent||'')+' · Edge '+pp(p.edge)+' · '+esc(cap(p.segment||''))+'</small></div><div class="eng-odds"><strong>'+am(p.odds_american)+'</strong><span class="mini">'+dollars(p.stake*(pool.size/1000))+'</span></div><button type="button" class="btn tiny '+(on?'subtle':'primary')+'" onclick="Engine.poolToggle('+p.pick_id+')">'+(on?'Unpick':'Include')+'</button></div>'
  }).join('')
  return '<div class="eng-set"><div class="eyebrow">The set · ranked by edge</div>'+rows+'</div>'
 }
 function runPool(){
  if(!feed||!feed.picks.length){notify('No engine picks to simulate yet.');return}
  const picks=selPicks()
  if(!picks.length){notify('No picks selected — include at least one ticket, or tap Pick top bets for me.');return}
  const scale=pool.size/1000
  const legs=picks.map(p=>({prob:p.model_prob,stake:p.stake*scale,win:p.stake*scale*(p.odds_decimal-1)}))
  const totalIn=legs.reduce((a,l)=>a+l.stake,0)
  let state=987654321
  const rng=()=>{state=(Math.imul(1664525,state)+1013904223)>>>0;return state/4294967296}
  const n=pool.trials,res=new Float64Array(n)
  for(let i=0;i<n;i++){let pnl=0;for(const l of legs)pnl+=rng()<l.prob?l.win:-l.stake;res[i]=pnl}
  const sorted=[...res].sort((a,b)=>a-b)
  const median=sorted[Math.floor(n/2)],best=sorted[n-1],worst=sorted[0]
  const pProfit=res.reduce((a,x)=>a+(x>0?1:0),0)/n
  const totalContrib=pool.people.reduce((a,p)=>a+(+p.amount||0),0)
  const people=pool.people.map(p=>{const share=totalContrib>0?(+p.amount||0)/totalContrib:0
   return {name:p.name||'—',amount:+p.amount||0,units:(+p.amount||0)/100,share,typical:share*median,best:share*best,worst:share*worst}})
  const B=24,counts=new Array(B).fill(0),span=(best-worst)||1
  res.forEach(x=>{counts[Math.min(B-1,Math.floor((x-worst)/span*B))]++})
  const maxC=Math.max(...counts),medBucket=Math.min(B-1,Math.floor((median-worst)/span*B))
  const hist='<div class="pool-hist" aria-hidden="true">'+counts.map((c,i)=>{const mid=worst+(i+.5)/B*span;return '<i class="'+(i===medBucket?'med':mid<0?'neg':'')+'" style="height:'+Math.max(2,c/maxC*100)+'%"></i>'}).join('')+'</div>'
  pool.lastRun={median,best,worst,pProfit,totalIn,people}
  pool.results='<div class="eng-bigstats">'
   +bigStat('Typical result',sd(median),median>0?'green':median<0?'red':'','Best '+sd(best)+' · Worst '+sd(worst))
   +bigStat('Profit chance',pct(pProfit),'green',num(pool.trials)+' trials')
   +bigStat('Money in',dollars(totalIn),'','Typical back '+dollars(totalIn+median))
   +'</div>'
   +hist
   +'<div class="eng-shares">'+people.map(p=>'<span class="eng-share"><b>'+esc(p.name)+'</b><span class="'+color(p.typical)+'">'+sd(p.typical)+'</span><small>on '+dollars(p.amount)+' · '+pct(p.share,0)+'</small></span>').join('')+'</div>'
   +note('Shares follow contributions, so each person’s typical, best and worst scale with the pool’s. One unit is $100, the My bets convention. Simulation only — no bets are placed, and past simulation is not a promise.')
  const o=el('poolOut');if(o)o.innerHTML=pool.results
 }
 function poolPanel(){
  return panel('Pool predictor'+info('pool','pool predictor'),
   '<div class="eng-pool"><div class="eng-controls">'
   +'<div class="eng-field eng-poolfield"><span class="eng-flabel">Pool size</span><div class="eng-ctlrow">'
   +[1000,5000,10000].map(n=>'<button type="button" class="eng-preset" aria-pressed="'+(pool.size===n)+'" onclick="Engine.poolSize('+n+')">$'+num(n)+'</button>').join('')
   +'<span class="eng-amt"><i>$</i><input type="number" min="0" step="50" value="'+pool.size+'" aria-label="Custom pool amount" onchange="Engine.poolCustom(this.value)"></span></div></div>'
   +'<div class="eng-field"><span class="eng-flabel">Trials</span><select class="eng-select" onchange="Engine.poolTrials(this.value)">'+opts([[1000,'1,000'],[10000,'10,000'],[100000,'100,000'],[1000000,'1,000,000']],pool.trials)+'</select></div></div>'
   +poolSetRows()
   +'<div class="eng-people">'+pool.people.map((p,i)=>'<div class="eng-person"><input type="text" value="'+esc(p.name)+'" aria-label="Name" oninput="Engine.poolName('+i+',this.value)"><span class="eng-amt"><i>$</i><input type="number" min="0" step="10" value="'+p.amount+'" aria-label="Contribution" oninput="Engine.poolAmount('+i+',this.value)"></span><span class="mini" id="engShare'+i+'"></span></div>').join('')+'</div>'
   +'<div class="eng-cta">'+btn('Pick top bets for me','Engine.pickTop()','primary full eng-bigcta','bolt')+'</div>'
   +btn('Run pool simulation','Engine.runPool()','','sim')
   +'<div id="poolOut">'+(pool.results||note('Runs the selected set at the pool size — stakes scale from the engine’s $1,000 lane stakes, and every pick settles on the model’s own probability. This is a bankroll what-if beside the fight simulator, not a replacement for it.'))+'</div></div>')
 }

 // -- explainers (his circled-i treatment, his popup) ------------------
 const EXPLAIN={
  gate:['The gate','The engine must settle 300 paper bets with positive closing-line value and profit, a Brier score better than the market’s, calibration error under 5 points and max drawdown under 25% before real money is even discussed. Until then everything is paper.'],
  pool:['Pool predictor','A what-if for the group’s pooled bankroll. Contributions set each person’s share; the engine’s current picks are replayed thousands of times at pool scale. One unit is $100, as in My bets. Nothing here places a bet.'],
  panel:['Model panel','Every pick is priced independently by three model families — Sarosh’s champion, a challenger refit, and a logistic model on stat differentials that shares nothing with either — with the de-vigged market as the standing skeptic. Lock means they agree. Cap means they disagree, and the panel stakes the pick on its most skeptical price instead of the champion’s.'],
  sim:['Engine simulation','The engine’s own Monte Carlo, computed on the server during the daily cycle over the exact picks locked in the ledger. The Theoretical fights page simulates individual matchups; this simulates the bankroll.'],
  confidence:['Confidence','A 0–100 stamp on each pick. It is hard-capped at 49 while the pick’s segment (favorites, underdogs) has little settled history or poor calibration — the engine refuses to sound sure before it has earned it.']}
 function explain(key){const e=EXPLAIN[key];if(e)popup(e[0],'<p>'+esc(e[1])+'</p>')}

 // -- the view -----------------------------------------------------------
 function view(){
  const stamp=feed&&feed.odds_checked_at?'<div class="sync"><span>Odds checked<b>'+esc(when(feed.odds_checked_at,'stamp'))+' ET</b></span></div>':''
  const head=pageTitle('Engine','Paper trading · DraftKings · Analysis only · No wagers placed',stamp)
  if(!feed)return head+note(loading?'Loading the engine feed…':'Engine feed unavailable. Showing nothing rather than stale numbers — refresh shortly.')
  const h=feed.bankroll.headline,picks=feed.picks
  const expNet=picks.reduce((a,p)=>a+p.stake*(p.model_prob*p.odds_decimal-1),0)
  let out=head
  // Fork change — order: (a) the landing hero (summary line, #1
  // spotlight, ranked digest, passes in one line), (b) Pool predictor
  // directly under it, (c) the ledger detail (full tickets, bankroll,
  // simulation, settled, gate, training, movement, lanes).
  out+=heroBlock()
  out+=poolPanel()
  out+=ticketsPanel()
  out+='<div class="tiles">'+tile('Bankroll',dollars(h.total))+tile('Staked · '+picks.length+' live',dollars(h.staked))+tile('Free cash',dollars(h.free))+tile('Expected net',sd(expNet),expNet>0?'green':expNet<0?'red':'')+'</div>'
  out+=simPanel()
  out+=panel('Settled results',feed.settled.length?grid(['Lane','Selection','Result','Stake','P/L'],feed.settled.map(b=>[esc(b.lane),esc(b.selection),esc(cap(b.result)),dollars(b.stake),'<span class="'+color(b.profit)+'">'+sd(b.profit)+'</span>'])):note('No settled engine bets yet.'+(picks.length?' First up: '+esc(picks[0].selection)+' · '+esc(when(picks[0].starts_at,'full'))+'.':'')))
  out+=gatePanel()
  out+=trainingPanel()
  out+=movePanel()
  out+=lanesPanel()
  return out
 }
 return {view,mount,load,runPool,pickTop,poolToggle,poolSize,poolCustom,poolTrials,poolName,poolAmount,explain,
         get feed(){return feed},get pool(){return pool},get lastRun(){return pool.lastRun}}
})()

// Install: one more nav section, in the app's own idiom. titles drives
// setNav() and readRoute(); render() is wrapped so 'engine' dispatches
// here and every other view keeps the original renderer untouched.
//
// Fork changes (ours, marked): Engine LEADS the nav instead of sitting
// last, and it is the landing view. boot.js resolves an empty hash via
// readRoute('') and falls back to 'card'; mapping only the empty route
// to 'engine' makes Top bets + the Pool predictor what the app opens
// on, while every explicit hash (#card, #sim/…, #picks) and every nav
// tap keeps his original routing exactly as it was.
if(typeof titles!=='undefined'){
 titles.engine=['bolt','Engine']
 const _flRest={...titles};for(const k of Object.keys(titles))delete titles[k]
 titles.engine=_flRest.engine;for(const k of Object.keys(_flRest))if(k!=='engine')titles[k]=_flRest[k]
 if(typeof shortTitles!=='undefined')shortTitles.engine='Engine'
 if(typeof readRoute==='function'){
  const _flReadRoute=readRoute
  readRoute=function(key){return key?_flReadRoute(key):'engine'}
 }
 const _flRender=render
 render=function(){
  if(active==='engine'){
   if(typeof Sports!=='undefined'&&typeof window!=='undefined'&&window.location)Sports.leagueBar()
   setNav()
   if(main.setAttribute)main.setAttribute('data-page','engine')
   main.innerHTML=Engine.view()
   Engine.mount()
   return
  }
  _flRender()
 }
}
