import {useCallback} from 'react';
import React, {useEffect, useLayoutEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import {ArrowDownLeft, ArrowUpRight, Bell, ChartPie, ChevronRight, CircleHelp, Eye, EyeOff, House, RefreshCw, ShieldCheck, UserRound, Wallet} from 'lucide-react';
import {DEFAULT_THEME, FloatingBackground, FloatingObjects, getTheme, ThemeGallery} from './appearance';
import './style.css';
import {LinkedInbox, SupportPreview} from './inbox';
import {LaunchCoin} from './launch-coin';
import {ReserveAddresses} from './reserve-addresses';
import {MiningPool} from './mining-pool';
import {TransactionPinSetup} from './transaction-pin';
import {LaunchWallet} from './launch-wallet';
import {Notifications} from './notifications';

type Telegram = {initData?:string; colorScheme?:string; ready:()=>void; expand:()=>void; setHeaderColor?:(color:string)=>void; setBackgroundColor?:(color:string)=>void};
const tg = (window as Window & {Telegram?:{WebApp?:Telegram}}).Telegram?.WebApp;
tg?.ready(); tg?.expand();

type Asset = {network:string; symbol:string; name:string; available:string; reserved:string; realized:string; estimated_usd:string|null};
type Profile = {brand:string;theme:string;can_brand:boolean;demo:boolean;name:string; legal_name:string|null;email:string|null;identity:string;notifications:boolean;admin:boolean};
type RequestRow = {id:number;network:string;kind:string;state:string;amount?:string;fee?:string;total?:string;address?:string;receipt?:string};
type Portfolio = {assets:Asset[]; prices:{timestamp:string|null;source:string;stale:boolean}};
type Ticket = {id:number;subject:string;status:string;messages?:{id:number;staff:number;created:string;body:string}[]};
type Entry = {id:number;network:string;kind:string;amount:string;created:string};
type Ops = {reconciliation:{symbol:string;available:string;reserved:string;discrepancies:number[]}[];ledger:{network:string;kind:string;amount:string;created:string}[];accounts:number; adapter:string; worker:string; pending_identities:number[];pending_payouts:{id:number;network:string}[];tickets:Ticket[];audit:{actor:number;action:string;record_id:number;created:string}[]};
const pages = [{label:'Home',icon:House},{label:'Portfolio',icon:ChartPie},{label:'Wallet',icon:Wallet},{label:'Support',icon:CircleHelp},{label:'Profile',icon:UserRound}];
const money = new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',minimumFractionDigits:2,maximumFractionDigits:2});
const status:Record<string,string> = {draft:'Preview',pending:'In review',credit:'Credited',paid:'Simulated payout',reject:'Declined',expired:'Canceled'};

function App(){
 const accessMode=tg?.initData?'telegram':'browser';
 const [token,setToken]=useState(()=>sessionStorage.getItem('nora_access_mode')===accessMode?(sessionStorage.getItem('nora_demo_token')||''):'');
 const [page,setPage]=useState('Home'),[profile,setProfile]=useState<Profile>(),[portfolio,setPortfolio]=useState<Portfolio>();
 const [error,setError]=useState(''),[busy,setBusy]=useState(false),[online,setOnline]=useState(navigator.onLine);
 const [hidden,setHidden]=useState(localStorage.getItem('nora_balance_hidden')==='1');
 const [asset,setAsset]=useState('BTC'),[period,setPeriod]=useState('1W'),[chart,setChart]=useState<{points:[string,string][];symbol:string}>();
 const [requests,setRequests]=useState<RequestRow[]>([]),[detail,setDetail]=useState<RequestRow>(),[reqStatus,setReqStatus]=useState(''),[reqNext,setReqNext]=useState<number|null>(null);
 const [entries,setEntries]=useState<Entry[]>([]),[next,setNext]=useState<number|null>(null),[filter,setFilter]=useState(''),[kind,setKind]=useState(''),[date,setDate]=useState('');
 const [mode,setMode]=useState('deposit'),[amount,setAmount]=useState(''),[destination,setDestination]=useState('demo:wallet'),[draft,setDraft]=useState<RequestRow>();
 const [tickets,setTickets]=useState<Ticket[]>([]),[ticket,setTicket]=useState<Ticket>(),[subject,setSubject]=useState(''),[message,setMessage]=useState('');
 const [legal,setLegal]=useState(''),[email,setEmail]=useState(''),[notifications,setNotifications]=useState(true),[ops,setOps]=useState<Ops>(),[notice,setNotice]=useState('');
 const [themePreview,setThemePreview]=useState<string|null>(null);
 const [brandDraft,setBrandDraft]=useState(''),[chartPoint,setChartPoint]=useState<number|null>(null);
 const [statementPeriod,setStatementPeriod]=useState('30d');
 const [wallets,setWallets]=useState<{network:string;address:string}[]>([]),[txid,setTxid]=useState('');
 const [supportRequest,setSupportRequest]=useState<number>(),[supportTicket,setSupportTicket]=useState<number>();
 const [linkedMode,setLinkedMode]=useState('deposit'),[payoutAddresses,setPayoutAddresses]=useState<{network:string;address:string}[]>([]);
 const [payoutNetwork,setPayoutNetwork]=useState('ETH'),[payoutAddress,setPayoutAddress]=useState(''),[payoutAmount,setPayoutAmount]=useState('');
 const [linkedDraft,setLinkedDraft]=useState<RequestRow>();
 const [operationKey,setOperationKey]=useState(()=>crypto.randomUUID());

 const api = useCallback(async <T,>(path:string, options:RequestInit={}, key=token):Promise<T> => {
   const response=await fetch(path,{...options,headers:{'Content-Type':'application/json',...(key?{Authorization:'Bearer '+key}:{}),...options.headers}});
   if(!response.ok){const err=await response.json().catch(()=>({}));throw new Error(typeof err.detail==='string'?err.detail:'Check the information and try again.');}
   return response.json();
 }, [token]);
 const post=<T,>(url:string,body:unknown={},method='POST')=>api<T>(url,{method,body:JSON.stringify(body)});
 const run=async(fn:()=>Promise<void>)=>{setBusy(true);setError('');setNotice('');try{await fn();}catch(err){setError(err instanceof Error?err.message:'Request failed.');}finally{setBusy(false);}};
 async function load(key=token){
   const [me,view]=await Promise.all([api<Profile>('/api/me',{},key),api<Portfolio>('/api/portfolio',{},key)]);
   setProfile(me);setBrandDraft(me.brand);setPortfolio(view);setLegal(me.legal_name||'');setEmail(me.email||'');setNotifications(me.notifications);
 }
 async function start(){
   let key=token;
   if(!key){
     const previewKey = new URLSearchParams(location.hash.slice(1)).get('preview');
     const data = tg?.initData
       ? await post<{token:string}>('/api/auth/telegram',{init_data:tg.initData})
       : await api<{token:string}>('/api/auth/local-preview',{method:'POST',
           headers:previewKey ? {'X-Nora-Preview-Key': previewKey} : {}});
     if(previewKey) history.replaceState(null,'',location.pathname+location.search);
     key=data.token;setToken(key);sessionStorage.setItem('nora_demo_token',key);sessionStorage.setItem('nora_access_mode',accessMode);
   }
   try{
     await load(key);
     const route = new URLSearchParams(location.search).get('open');
     const match = route?.match(/^(request|ticket):([0-9]{1,12})$/);
     if(match?.[1]==='request'){
       setPage('Wallet');
       const me = await api<Profile>('/api/me',{},key);
       if(!me.demo)setWallets((await api<{wallets:{network:string;address:string}[]}>('/api/linked/wallets',{},key)).wallets);
       setDetail(await api<RequestRow>('/api/requests/'+match[2],{},key));
     }else if(match?.[1]==='ticket'){
       setPage('Support');
       setTicket(await api<Ticket>('/api/support/tickets/'+match[2],{},key));
     }
   }catch(e){sessionStorage.removeItem('nora_demo_token');setToken('');throw e;}
 }
 useEffect(()=>{void run(start);const change=()=>setOnline(navigator.onLine);window.addEventListener('online',change);window.addEventListener('offline',change);return()=>{window.removeEventListener('online',change);window.removeEventListener('offline',change);};},[]);
 useEffect(()=>{if(token && (page==='Home'||page==='Portfolio')){
   let current=true;
   api<typeof chart>('/api/portfolio/history?'+new URLSearchParams({network:asset,period})).then(data=>{if(current)setChart(data);}).catch(err=>{if(current)setError(err.message);});
   return()=>{current=false;};
 }},[token,page,asset,period]);
 async function ledger(offset=0){
   const data=await api<{items:Entry[];next:number|null}>('/api/activity?'+new URLSearchParams({network:filter,kind,since:date,offset:String(offset)}));
   setEntries(old=>offset?[...old,...data.items]:data.items);setNext(data.next);
 }
 async function track(offset=0){
   const data=await api<{items:RequestRow[];next:number|null}>('/api/requests?'+new URLSearchParams({status:reqStatus,offset:String(offset)}));
   setRequests(old=>offset?[...old,...data.items]:data.items);setReqNext(data.next);
 }
 async function navigate(target:string){
   setPage(target);setDetail(undefined);setTicket(undefined);
   if(target==='Wallet'){await track(); if(profile?.demo===false){
     const [receive,payout,updated]=await Promise.all([
       api<{wallets:{network:string;address:string}[]}>('/api/linked/wallets'),
       api<{addresses:{network:string;address:string}[]}>('/api/linked/withdrawal-addresses'),
       api<Portfolio>('/api/portfolio'),
     ]);
     setWallets(receive.wallets);setPayoutAddresses(payout.addresses);setPortfolio(updated);
     setPayoutAddress(payout.addresses.find(wallet=>wallet.network===payoutNetwork)?.address||'');
   }}
   if(target==='Activity')await ledger();
   if(target==='Support'&&profile?.demo)setTickets(await api<Ticket[]>('/api/support/tickets'));
   if(target==='Operations')setOps(await api<Ops>('/api/ops'));
 }
 const switchPage=(target:string)=>{setSupportRequest(undefined);setSupportTicket(undefined);void run(()=>navigate(target));};
 const mask=(value:string)=>hidden?'••••':value;
 const current=portfolio?.assets.find(a=>a.network===asset);
 const brand=profile?.brand||'Nora Invest';
 const chosenTheme=getTheme(themePreview||profile?.theme);
 useLayoutEffect(()=>{
   const root=document.documentElement;
   root.dataset.palette=chosenTheme.id;
   root.style.colorScheme=chosenTheme.scheme;
   const colors={bg:chosenTheme.bg,panel:chosenTheme.panel,line:chosenTheme.line,text:chosenTheme.text,
     mute:chosenTheme.muted,accent:chosenTheme.accent,soft:chosenTheme.soft,nav:chosenTheme.nav,
     glow:chosenTheme.secondary,ink:chosenTheme.ink};
   Object.entries(colors).forEach(([key,color])=>root.style.setProperty('--'+key,color));
   document.querySelector('meta[name="theme-color"]')?.setAttribute('content',chosenTheme.bg);
   try{tg?.setHeaderColor?.(chosenTheme.bg);tg?.setBackgroundColor?.(chosenTheme.bg);}catch{/* Older Telegram clients retain native chrome. */}
 },[chosenTheme]);
 useEffect(()=>{document.title=brand;},[brand]);
 const estimate=portfolio?.assets.reduce((n,a)=>n+Number(a.estimated_usd),0)||0;
 function icon(network:string){
   const logo = network === 'BTC' ? 'bitcoin' : network === 'ETH' ? 'ethereum' : undefined;
   return <span className={'coin '+network}>{logo
     ? <img src={`/coins/${logo}.png`} alt="" width={24} height={24}/>
     : '◈'}</span>;
 }
 function transactionList(){return <div className="stack">{requests.length?requests.map(r=><button className="item" key={r.id} onClick={()=>void run(async()=>setDetail(await api<RequestRow>('/api/requests/'+r.id)))}><span className="event-icon">{r.kind==='deposit'?<ArrowDownLeft size={18}/>:<ArrowUpRight size={18}/>}</span><span><b>{r.kind==='deposit'?'Deposit':'Withdrawal'} #{r.id}</b><small>{r.network} · {!profile?.demo&&r.state==="paid"?"Paid":status[r.state]||r.state}</small></span><ChevronRight size={18}/></button>):<p className="muted">Your requests will appear here.</p>}</div>;}
 function charts(){
   const points=chart?.points||[];
   const values=points.map(p=>Number(p[1]));
   const times=points.map(p=>Date.parse(p[0].replace(' ','T')+'Z'));
   const low=Math.min(...values), high=Math.max(...values);
   const span=Math.max(1,(times.at(-1)||0)-(times[0]||0));
   const coords=values.map((v,i)=>[4+(times[i]-times[0])*268/span,high===low?59:101-(v-low)*87/(high-low)]);
   const selected=chartPoint===null?null:coords[chartPoint];
   const tick=(value:number)=>new Intl.NumberFormat('en',{maximumSignificantDigits:4,notation:'compact'}).format(value);
   const path=coords.length?'M'+coords[0].join(' ')+coords.slice(1).map(([x,y])=>' H'+x+' V'+y).join(''):'';
   return <section className="card market-chart"><div className="section-head"><div><h2>{chart?.symbol||asset} balance history</h2><p className="muted">{profile?.demo?"Simulated ledger":"Bot ledger"} · UTC</p></div></div>
   <div className="segments">{['1D','1W','1M','1Y','ALL'].map(p=><button aria-pressed={period===p} key={p} onClick={()=>{setChartPoint(null);setPeriod(p);}}>{p}</button>)}</div>
   {hidden?<p className="muted">Balance history is hidden.</p>:<>
   <div className="chart-value">{selected&&chartPoint!==null?<><b>{points[chartPoint][1]} {chart?.symbol}</b><small>{points[chartPoint][0]} UTC</small></>:<small>Tap the chart to inspect a recorded balance</small>}</div>
   <svg viewBox="0 0 336 113" className="chart" role="img" aria-label="Native balance history" onPointerLeave={()=>setChartPoint(null)} onPointerDown={e=>{
     if(!coords.length)return;
     const rect=e.currentTarget.getBoundingClientRect();
     const x=(e.clientX-rect.left)*336/rect.width;
     const closest=coords.reduce((best,point,index)=>Math.abs(point[0]-x)<=Math.abs(coords[best][0]-x)?index:best,0);
     setChartPoint(closest);
   }}>
   <path d="M4 14H272 M4 58H272 M4 101H272 M4 14V101 M71 14V101 M138 14V101 M205 14V101 M272 14V101" className="gridlines"/>
   {coords.length>0&&<><path d={path+' L272 101 L4 101 Z'} className="area"/><path d={path} className="line"/>
   <text x="280" y="18" className="axis-label">{tick(high)}</text>
   {high!==low&&<text x="280" y="104" className="axis-label">{tick(low)}</text>}
   {selected&&<><path d={`M${selected[0]} 14V101 M4 ${selected[1]}H272`} className="crosshair"/><circle cx={selected[0]} cy={selected[1]} r="3.5" className="chart-dot"/></>}</>}
   </svg>
   </>}
   <div className="chart-foot"><span>{points[0]?.[0].slice(0,10)}</span><span>{points.at(-1)?.[0].slice(0,10)}</span></div></section>;
 }
 function balances(){return <section className="card"><div className="section-head"><h2>Assets</h2><button className="link" onClick={()=>switchPage('Activity')}>Activity <ChevronRight size={14}/></button></div>
   {portfolio?.assets.map(a=><button key={a.network} className="item" onClick={()=>{setAsset(a.network);switchPage('Portfolio');}}>{icon(a.network)}<span><b>{a.name}</b><small>{a.symbol}</small></span><span className="right"><b>{mask(a.available)} {a.symbol}</b><small>{a.estimated_usd===null?"":mask(money.format(Number(a.estimated_usd)))}</small></span></button>)}</section>;}
 async function submitMoney(){
   const res=await post<RequestRow>(mode==='deposit'?'/api/demo/deposits':'/api/demo/withdrawals/preview',{network:asset,amount,key:operationKey,destination:mode==='withdrawal'?destination:''});
   if(mode==='withdrawal')setDraft(res);else{setDetail(res);setAmount('');setOperationKey(crypto.randomUUID());}
   setPortfolio(await api<Portfolio>('/api/portfolio'));await track();
 }
 async function finish(action:string){
   if(!draft)return;
   setDetail(await post<RequestRow>('/api/demo/withdrawals/'+draft.id+'/'+action));setDraft(undefined);setAmount('');setOperationKey(crypto.randomUUID());
   setPortfolio(await api<Portfolio>('/api/portfolio'));await track();
 }
 async function saveLinkedAddress(){
   const result=await post<{addresses:{network:string;address:string}[]}>('/api/linked/withdrawal-addresses',
     {network:payoutNetwork,address:payoutAddress.trim()},'PUT');
   setPayoutAddresses(result.addresses);setNotice('Address saved in Nora Invest and Telegram.');
 }
 async function finishLinked(action:string){
   if(!linkedDraft)return;
   const result=await post<RequestRow>('/api/linked/withdrawals/'+linkedDraft.id+'/'+action);
   setDetail(result);setLinkedDraft(undefined);setPayoutAmount('');
   setNotice(action==='confirm'?'Withdrawal submitted for admin review.':'Withdrawal preview canceled.');
   setPortfolio(await api<Portfolio>('/api/portfolio'));await track();
 }
 async function download(fmt:string, audit=false){
   const response=await fetch(audit?'/api/ops/audit.csv':'/api/statements/'+statementPeriod+'/'+fmt,{headers:{Authorization:'Bearer '+token}});
   if(!response.ok)throw new Error('Statement could not be downloaded.');
   const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=audit?'nora-demo-audit.csv':(profile?.demo?'nora-demo.':'nora-statement.')+fmt;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 return <TransactionPinSetup required={profile?.demo === false} api={api}><div className="shell"><FloatingBackground/><header><div className="brand"><span className="brand-icon">{Array.from(brand)[0]?.toUpperCase()}</span><span>{brand}</span></div><div className="header-actions">{profile?.demo===false&&<button className="notification-toggle" aria-label="Notifications" aria-pressed={page==='Notifications'} onClick={()=>switchPage('Notifications')}><Bell size={18}/></button>}
 <span className="demo">● {profile?.demo===false?"BOT ACCOUNT":"DEMO"}</span></div></header>
 <main>
 {!online&&<p role="status" className="alert">You’re offline. Reconnect to refresh your account.</p>}
 {error&&<div role="alert" className="alert">{error} <button onClick={()=>void run(profile?()=>navigate(page):start)}>Retry</button></div>}
 {notice&&<p role="status" className="notice">{notice}</p>}
 {!profile?(busy?<div aria-label="Loading" className="skeleton"/>:<section className="card"><h1>Open in Telegram</h1><p>Use the Nora Invest development bot to open your demo account.</p><button onClick={()=>void run(start)}>Retry</button></section>):<>
 {page==='Home'&&<><section className="hero"><FloatingObjects/><div className="hero-top"><span>{profile.demo?"SIMULATED PORTFOLIO":brand.toUpperCase()+" PORTFOLIO"}</span><button className="eye" aria-label={hidden?'Reveal balance':'Hide balance'} onClick={()=>{setHidden(!hidden);localStorage.setItem('nora_balance_hidden',hidden?'0':'1');}}>{hidden?<EyeOff size={18}/>:<Eye size={18}/>}</button></div>
 <h1>{profile.demo?mask(money.format(estimate)):mask(current?.available||"0")+" "+(current?.symbol||asset)}</h1>
 <p>{profile.demo?"Estimated available · USD":"Available balance · synchronized with the bot ledger"}</p>
 <small>{profile.demo?`Fixed demo prices · ${portfolio?.prices.timestamp?.slice(0,10)} · stale`:"Tap an asset to see its balance and activity."}</small></section>
 <div className="greeting"><div><h2>Hello, {profile.name.split(' ')[0]}</h2><p className="muted">Account · {profile.identity}</p></div><button aria-label="Refresh balances" onClick={()=>void run(()=>load())}><RefreshCw size={17}/></button></div>
 <div className="quick"><button onClick={()=>{setMode('deposit');setLinkedMode('deposit');switchPage('Wallet');}}><ArrowDownLeft size={19}/> {profile.demo?"Deposit demo funds":"Deposit"}</button><button onClick={()=>switchPage('Support')}><CircleHelp size={19}/> Get help</button></div>
 {!profile.demo&&<section className="card"><div className="section-head">
   <h2>Mining Pool</h2><button onClick={()=>switchPage('MiningPool')}>Open pool</button>
 </div><p className="muted">Choose a network and save your payout address.</p></section>}
 {charts()}{balances()}<section className="card"><h2>Recent activity</h2><p className="muted">Review your ledger and request receipts.</p><button onClick={()=>switchPage('Activity')}>View activity</button></section>
 {!profile.demo&&<>
   <LaunchCoin api={api} admin={profile.can_brand}/>
   <SupportPreview api={api} open={id=>{setSupportRequest(undefined);setSupportTicket(id);void run(()=>navigate('Support'));}}/>
 </>}</>}
 {page==='Portfolio'&&<><h1>Portfolio</h1>{balances()}{current&&<section className="card"><div className="section-head"><h2>{current.name}</h2>{icon(current.network)}</div><dl><dt>Available</dt><dd>{mask(current.available)} {current.symbol}</dd><dt>Reserved</dt><dd>{mask(current.reserved)} {current.symbol}</dd><dt>Realized P/L</dt><dd>{mask(current.realized)} {current.symbol}</dd><dt>Unrealized P/L</dt><dd>Unavailable</dd><dt>Cost basis</dt><dd>Unavailable</dd></dl></section>}{charts()}</>}
 {page==='Wallet'&&!profile.demo&&<><h1>Wallet</h1>
 <div className="segments"><button aria-pressed={linkedMode==='deposit'} onClick={()=>setLinkedMode('deposit')}>Deposit</button><button aria-pressed={linkedMode==='withdrawal'} onClick={()=>setLinkedMode('withdrawal')}>Withdraw</button></div>
 {linkedMode==='deposit'&&<section className="card"><h2><ArrowDownLeft size={17}/> Deposit</h2>
 {wallets.length?wallets.map(wallet=><div className="receipt" key={wallet.network}><b>{wallet.network==="ETH"?"Ethereum · ETH":wallet.network}</b><p>{wallet.address}</p><button onClick={()=>void run(async()=>{await navigator.clipboard.writeText(wallet.address);setNotice("Deposit address copied.");})}>Copy address</button>
 <form onSubmit={e=>{e.preventDefault();void run(async()=>{const result=await post<{message:string}>('/api/linked/deposits',{network:wallet.network,address:wallet.address,txid});setTxid('');setNotice(result.message);await track();});}}>
 <label>Transaction ID<input required value={txid} onChange={e=>setTxid(e.target.value)} placeholder="Paste after sending"/></label><button className="primary" disabled={busy}>Submit for review</button></form>
 <p className="muted">Use the displayed network and its native asset only. Your balance updates after blockchain confirmation and admin attribution.</p></div>):<p className="muted">No deposit address is available for this account.</p>}</section>}
 {linkedMode==='withdrawal'&&<section className="card"><h2><ArrowUpRight size={17}/> Withdraw</h2>
 {linkedDraft?<><h3>Review withdrawal #{linkedDraft.id}</h3><dl><dt>Network</dt><dd>{linkedDraft.network}</dd><dt>Amount to reserve</dt><dd>{linkedDraft.amount} {portfolio?.assets.find(a=>a.network===linkedDraft.network)?.symbol}</dd><dt>Destination</dt><dd>{linkedDraft.address}</dd></dl><p className="muted">Confirm to reserve this amount and send the request to the admin for payout.</p><div className="quick"><button className="primary" disabled={busy} onClick={()=>void run(()=>finishLinked('confirm'))}>Confirm withdrawal</button><button disabled={busy} onClick={()=>void run(()=>finishLinked('cancel'))}>Cancel</button></div></>:
 <form onSubmit={e=>{e.preventDefault();void run(async()=>setLinkedDraft(await post<RequestRow>('/api/linked/withdrawals/preview',{network:payoutNetwork,address:payoutAddress.trim(),amount:payoutAmount.trim()})));}}>
 <label>Asset and network<select value={payoutNetwork} onChange={e=>{setPayoutNetwork(e.target.value);setPayoutAddress(payoutAddresses.find(a=>a.network===e.target.value)?.address||'');}}><option value="BTC">BTC · Bitcoin</option><option value="ETH">ETH · Ethereum</option><option value="BSC">BNB · BNB Smart Chain</option></select></label>
 <p className="muted">Available · {mask(portfolio?.assets.find(a=>a.network===payoutNetwork)?.available||"0")} {portfolio?.assets.find(a=>a.network===payoutNetwork)?.symbol}</p>
 <label>Destination wallet address<input required value={payoutAddress} onChange={e=>setPayoutAddress(e.target.value)} placeholder="Paste a mainnet address"/></label>
 <button type="button" disabled={busy||!payoutAddress.trim()} onClick={()=>void run(saveLinkedAddress)}>Save address for next time</button>
 <label>Amount<input required inputMode="decimal" value={payoutAmount} onChange={e=>setPayoutAmount(e.target.value)} placeholder="0.00"/></label><button className="primary" disabled={busy}>Preview withdrawal</button>
 </form>}</section>}
 <section className="card"><h2>Request tracker</h2>{transactionList()}{reqNext!==null&&<button onClick={()=>void run(()=>track(reqNext))}>More requests</button>}
 {detail&&<div className="receipt"><h3>Request #{detail.id}</h3><p>{detail.state==='paid'?'Paid':status[detail.state]} · {detail.network} {detail.amount}</p><p>{detail.receipt}</p><button onClick={()=>{setSupportRequest(detail.id);void run(()=>navigate('Support'));}}>Get help with this request</button></div>}</section>
 </>}
 {page==='Wallet'&&profile.demo&&<><h1>Wallet</h1><p className="muted">Simulated funds only. Never send crypto.</p><section className="card"><div className="segments">{['deposit','withdrawal'].map(m=><button key={m} aria-pressed={mode===m} onClick={()=>{setMode(m);setDraft(undefined);setOperationKey(crypto.randomUUID());}}>{m==='deposit'?'Simulate deposit':'Simulate withdrawal'}</button>)}</div>
 {draft?<><h2>Review withdrawal</h2><dl><dt>Destination</dt><dd>{draft.address}</dd><dt>Amount</dt><dd>{draft.amount} {draft.network}</dd><dt>Fee</dt><dd>0</dd><dt>Total debit</dt><dd>{draft.total} {draft.network}</dd></dl><div className="quick"><button className="primary" disabled={busy} onClick={()=>void run(()=>finish('confirm'))}>Confirm simulation</button><button disabled={busy} onClick={()=>void run(()=>finish('cancel'))}>Cancel</button></div></>:<form onSubmit={e=>{e.preventDefault();void run(submitMoney);}}><label>Asset and network<select value={asset} onChange={e=>{setAsset(e.target.value);setOperationKey(crypto.randomUUID());}}><option value="BTC">BTC · Bitcoin</option><option value="ETH">ETH · Ethereum</option><option value="BSC">BNB · BNB Smart Chain</option></select></label><label>Amount<input required value={amount} inputMode="decimal" onChange={e=>{setAmount(e.target.value);setOperationKey(crypto.randomUUID());}} placeholder="0.00"/></label>{mode==='withdrawal'&&<label>Simulated destination<input required value={destination} onChange={e=>{setDestination(e.target.value);setOperationKey(crypto.randomUUID());}}/></label>}<button className="primary" disabled={busy}>{mode==='deposit'?'Credit simulated deposit':'Preview withdrawal'}</button></form>}</section>
 <section className="card"><div className="section-head"><h2>Request tracker</h2><button onClick={()=>void run(()=>track())} aria-label="Refresh requests"><RefreshCw size={16}/></button></div>
 <div className="filter"><select aria-label="Request status" value={reqStatus} onChange={e=>setReqStatus(e.target.value)}><option value="">All statuses</option>{Object.entries(status).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select><button onClick={()=>void run(()=>track())}>Apply</button></div>{transactionList()}{reqNext!==null&&<button onClick={()=>void run(()=>track(reqNext))}>More requests</button>}
 {detail&&<div className="receipt"><h3>Simulated receipt #{detail.id}</h3><p>{status[detail.state]} · {detail.network} · {detail.amount}</p><p>{detail.receipt}</p>{detail.address&&<p>{detail.address}</p>}</div>}</section></>}
 {page==='Activity'&&<><h1>Activity</h1><section className="card"><h2>Ledger entries</h2><div className="filter"><select aria-label="Filter by asset" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">All assets</option>{portfolio?.assets.map(a=><option key={a.network} value={a.network}>{a.symbol}</option>)}</select><select aria-label="Filter by type" value={kind} onChange={e=>setKind(e.target.value)}><option value="">All types</option>{['deposit','trade result','withdrawal reserved','withdrawal released'].map(k=><option key={k}>{k}</option>)}</select><input aria-label="From date" type="date" value={date} onChange={e=>setDate(e.target.value)}/><button onClick={()=>void run(()=>ledger())}>Apply</button></div>
 {entries.length?entries.map(entry=><div className="item" key={entry.id}>{icon(entry.network)}<span><b>{entry.kind}</b><small>{entry.created} UTC</small></span><b className="right">{mask(entry.amount)}</b></div>):<p className="muted">No entries match these filters.</p>}{next!==null&&<button onClick={()=>void run(()=>ledger(next))}>More entries</button>}</section>
 <section className="card"><h2>{profile.demo?"Demo statements":"Account statements"}</h2><label>Statement period<select value={statementPeriod} onChange={e=>setStatementPeriod(e.target.value)}><option value="30d">Last 30 days</option><option value="all">All time</option></select></label><div className="quick">{['csv','pdf'].map(f=><button key={f} onClick={()=>void run(()=>download(f))}>Download {f.toUpperCase()}</button>)}</div></section></>}
 {page==='Notifications'&&!profile.demo&&<Notifications api={api} onSupport={id=>{setSupportTicket(id);setSupportRequest(undefined);void run(()=>navigate('Support'));}}/>}
 {page==='Support'&&!profile.demo&&<LinkedInbox api={api} admin={false} requestId={supportRequest} initialTicket={supportTicket}/>}
 {page==='Support'&&profile.demo&&<><h1>Support</h1><section className="card"><h2>Demo help</h2><p className="muted">No real payments or identity documents are accepted in this demo. Use a ticket to report an issue.</p></section><section className="card"><h2>Your tickets</h2>{tickets.map(t=><button className="item" key={t.id} onClick={()=>void run(async()=>setTicket(await api<Ticket>('/api/support/tickets/'+t.id)))}><span><b>{t.subject}</b><small>{t.status}</small></span><ChevronRight size={18}/></button>)}
 {ticket?<><h3>{ticket.subject}</h3>{ticket.messages?.map(m=><div className="receipt" key={m.id}><small>{m.staff?'Staff':'You'} · {m.created}</small><p>{m.body}</p></div>)}{ticket.status!=='resolved'&&<form onSubmit={e=>{e.preventDefault();void run(async()=>{setTicket(await post<Ticket>('/api/support/tickets/'+ticket.id+'/messages',{body:message}));setMessage('');});}}><label>Reply<textarea value={message} onChange={e=>setMessage(e.target.value)} required/></label><button className="primary" disabled={busy}>Send reply</button></form>}<button onClick={()=>{setTicket(undefined);setMessage('');}}>New ticket</button></>:<form onSubmit={e=>{e.preventDefault();void run(async()=>{setTicket(await post<Ticket>('/api/support/tickets',{subject,body:message}));setTickets(await api<Ticket[]>('/api/support/tickets'));setSubject('');setMessage('');});}}><label>Subject<input required value={subject} onChange={e=>setSubject(e.target.value)}/></label><label>Message<textarea required value={message} onChange={e=>setMessage(e.target.value)}/></label><button className="primary" disabled={busy}>Create ticket</button></form>}</section></>}
 {page==='MiningPool'&&!profile.demo&&<MiningPool api={api} admin={profile.can_brand} goHome={()=>switchPage('Home')}/>}
 {page==='Reserve'&&!profile.demo&&<ReserveAddresses api={api}/>}
 {page==='TokenLaunch'&&profile.can_brand&&<><button onClick={()=>switchPage('Profile')}>← Admin settings</button>
   <h1>Token launch</h1><LaunchWallet api={api} onPublished={()=>switchPage('Home')}/></>}
 {page==='AdminInbox'&&profile.can_brand&&<LinkedInbox api={api} admin/>}
 {page==='Profile'&&!profile.demo&&<><h1>Profile</h1><button onClick={()=>switchPage('Reserve')}>Reserve payout addresses</button><section className="card"><h2>{profile.name}</h2><form onSubmit={e=>{e.preventDefault();void run(async()=>{
 setProfile(await post<Profile>('/api/linked/profile',{legal_name:legal,email},'PATCH'));setNotice('Profile saved in the bot and Mini App.');
 })}}><label>Full name<input value={legal} maxLength={120} readOnly={['pending','approved','uploading'].includes(profile.identity.toLowerCase())} onChange={e=>setLegal(e.target.value)}/></label>
 <label>Email<input type="email" value={email} onChange={e=>setEmail(e.target.value)}/></label><button className="primary" disabled={busy}>Save profile</button></form>
 <p>Identity · {profile.identity}</p><a href="https://t.me/Cloudkeyssbot">Open Telegram for ID review</a></section>
 {profile.can_brand&&<section className="card"><div className="section-head"><h2>Brand settings</h2><button onClick={()=>switchPage('AdminInbox')}>Admin inbox</button></div><button onClick={()=>switchPage('TokenLaunch')}>Token launch</button><form onSubmit={e=>{e.preventDefault();void run(async()=>{
   const updated=await post<{name:string}>('/api/linked/branding',{name:brandDraft},'PUT');
   setProfile({...profile,brand:updated.name});setBrandDraft(updated.name);setNotice('Brand name saved.');
 });}}><label>Brand name<input required maxLength={40} value={brandDraft} onChange={e=>setBrandDraft(e.target.value)}/></label><button disabled={busy} className="primary">Save brand name</button></form></section>}{profile.can_brand&&<ThemeGallery selected={chosenTheme.id} saved={profile.theme||DEFAULT_THEME.id} busy={busy}
 onSelect={setThemePreview} onReset={()=>setThemePreview(null)} onSave={()=>void run(async()=>{
   const result=await post<{theme:string}>('/api/linked/theme',{theme:chosenTheme.id},'PUT');
   setProfile({...profile,theme:result.theme});setThemePreview(null);setNotice('Theme saved.');
 })}/>}
 </>}
 {page==='Profile'&&profile.demo&&<><h1>Profile</h1><section className="card"><h2>{profile.name}</h2><p className="muted">Authenticated Telegram account</p><form onSubmit={e=>{e.preventDefault();void run(async()=>{setProfile(await post<Profile>('/api/me/preferences',{legal_name:legal,email,notifications},'PATCH'));setNotice('Preferences saved.');});}}><label>Legal name · use test data<input value={legal} onChange={e=>setLegal(e.target.value)}/></label><label>Email · use test data<input type="email" value={email} onChange={e=>setEmail(e.target.value)}/></label><p className="muted">Email verification is unavailable in demo.</p><label className="check"><input type="checkbox" checked={notifications} onChange={e=>setNotifications(e.target.checked)}/> Nonessential notifications</label><button className="primary" disabled={busy}>Save preferences</button></form></section>
 <section className="card"><h2><ShieldCheck size={19}/> Identity</h2><p>{profile.identity}</p><p className="muted">Only synthetic fixtures can be submitted. No identity documents are collected.</p><button onClick={()=>void run(async()=>setProfile(await post<Profile>('/api/demo/identity')))}>Submit synthetic identity</button></section>
 <section className="card"><h2>Session</h2><p className="muted">Telegram signs your launch. This session expires after 15 minutes.</p><div className="quick"><button onClick={()=>void run(async()=>{await post('/api/auth/logout');sessionStorage.removeItem('nora_demo_token');setToken('');setProfile(undefined);})}>Sign out</button>{profile.admin&&<button onClick={()=>switchPage('Operations')}>Operations console</button>}</div></section></>}
 {page==='Operations'&&profile.admin&&ops&&<><h1>Demo operations</h1><section className="card"><h2>Health</h2><p>{ops.accounts} accounts · {ops.adapter}</p><p className="muted">{ops.worker}</p><h3>Test identity queue</h3>{ops.pending_identities.map(id=><div className="quick" key={id}><span>#{id}</span>{['approve','decline'].map(action=><button key={action} onClick={()=>void run(async()=>setOps(await post<Ops>('/api/ops/review/identity/'+id+'/'+action)))}>{action}</button>)}</div>)}<h3>Test payout queue</h3>{ops.pending_payouts.map(p=><div className="quick" key={p.id}><span>#{p.id} · {p.network}</span>{['paid','decline'].map(action=><button key={action} onClick={()=>void run(async()=>setOps(await post<Ops>('/api/ops/review/payout/'+p.id+'/'+action)))}>{action}</button>)}</div>)}</section>
 <section className="card"><h2>Support queue</h2>{ops.tickets.map(t=><button className="item" key={t.id} onClick={()=>void run(async()=>setTicket(await api<Ticket>('/api/ops/tickets/'+t.id)))}>{t.subject} · {t.status}</button>)}{ticket&&<><h3>{ticket.subject}</h3>{ticket.messages?.map(m=><div className="receipt" key={m.id}><small>{m.staff?'Staff':'Customer'}</small><p>{m.body}</p></div>)}{ticket.status!=='resolved'&&<><label>Staff reply<textarea value={message} onChange={e=>setMessage(e.target.value)}/></label><div className="quick">{['reply','resolve'].map(action=><button key={action} disabled={busy} onClick={()=>void run(async()=>{setTicket(await post<Ticket>('/api/ops/tickets/'+ticket.id+'/'+action,{body:message}));setMessage('');setOps(await api<Ops>('/api/ops'));})}>{action}</button>)}</div></>}</>}</section>
 <section className="card"><h2>Demo reconciliation</h2>{ops.reconciliation.map(asset=><div className="receipt" key={asset.symbol}><b>{asset.symbol}</b><p>Available {asset.available} · Reserved {asset.reserved}</p><small>{asset.discrepancies.length?asset.discrepancies.length+' reserve discrepancies':'No reserve discrepancies found'}</small></div>)}</section>
 <section className="card"><h2>Recent ledger events</h2>{ops.ledger.map((event,i)=><p key={i}>{event.network} · {event.kind}<small>{event.amount} atomic units · {event.created} UTC</small></p>)}</section>
 <section className="card"><div className="section-head"><h2>Recent audit events</h2><button onClick={()=>void run(()=>download('csv',true))}>Export redacted CSV</button></div>{ops.audit.map((event,i)=><p key={i}>{event.action} · #{event.record_id}<small>{event.created} UTC</small></p>)}</section></>}
 </>}
 </main><nav>{pages.map(({label,icon:Icon})=><button key={label} aria-current={page===label?'page':undefined} onClick={()=>switchPage(label)} disabled={!profile}><Icon size={20}/><span>{label}</span></button>)}</nav></div></TransactionPinSetup>
}
createRoot(document.getElementById('root')!).render(<App/>);
