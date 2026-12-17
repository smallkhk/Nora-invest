import {useEffect,useState} from 'react';
import {Bell, ChevronRight, RefreshCw} from 'lucide-react';

type Api = <T>(path:string, options?:RequestInit)=>Promise<T>;
type Item = {id:number;text:string;unread:boolean;target:{kind:'request'|'support'|'trade';id:number}|null};
type Page = {items:Item[];next:number|null};
type Detail = {id?:number;kind?:string;network?:string;amount?:string;state?:string;receipt?:string;pair?:string;reference?:string;created?:string};
const stateLabels:Record<string,string>={draft:'Preview',pending:'In review',credit:'Credited',paid:'Paid',reject:'Declined',expired:'Canceled'};

export function Notifications({api,onSupport}: {api:Api;onSupport:(id:number)=>void}){
  const [items,setItems]=useState<Item[]>([]),[next,setNext]=useState<number|null>(null);
  const [detail,setDetail]=useState<Detail>(),[selected,setSelected]=useState<number>();
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function run(task:()=>Promise<void>){
    setBusy(true);setError('');
    try{await task();}catch(err){setError(err instanceof Error?err.message:'Try again.');}finally{setBusy(false);}
  }
  async function load(before?:number){
    const result=await api<Page>('/api/linked/notifications'+(before?'?before='+before:''));
    setItems(previous=>before?[...previous,...result.items]:result.items);setNext(result.next);
  }
  useEffect(()=>{void run(load);},[]);
  async function open(item:Item){
    setSelected(item.id);setDetail(undefined);
    if(item.target?.kind==='support')onSupport(item.target.id);
    else if(item.target){
      const prefix=item.target.kind==='request'?'/api/requests/':'/api/linked/trade-receipts/';
      setDetail(await api<Detail>(prefix+item.target.id));
    }
  }
  async function markRead(){
    await api('/api/linked/notifications/read',{method:'POST',body:JSON.stringify({through:items[0].id})});
    setItems(previous=>previous.map(item=>({...item,unread:false})));
  }
  return <>
    <div className="section-head"><h1>Notifications</h1><button aria-label="Refresh notifications" disabled={busy} onClick={()=>void run(load)}><RefreshCw size={17}/></button></div>
    {error&&<p role="alert" className="alert">{error}</p>}
    {detail&&<section className="card"><div className="section-head"><h2>{detail.pair?'Trade receipt':'Request #'+detail.id}</h2><button onClick={()=>{setDetail(undefined);setSelected(undefined);}}>Close</button></div>
      <dl>{detail.pair&&<><dt>Trading pair</dt><dd>{detail.pair}</dd></>}{detail.network&&<><dt>Network</dt><dd>{detail.network}</dd></>}
      {detail.state&&<><dt>Status</dt><dd>{stateLabels[detail.state]||detail.state}</dd></>}
      <dt>{detail.pair?'Realized result after fees':'Amount'}</dt><dd>{detail.amount||'Pending verification'}</dd>
      {detail.reference&&<><dt>Execution reference</dt><dd>{detail.reference}</dd></>}
      {detail.receipt&&<><dt>Transaction</dt><dd>{detail.receipt}</dd></>}
      {detail.created&&<><dt>Recorded</dt><dd>{detail.created} UTC</dd></>}</dl></section>}
    <section className="card"><div className="section-head"><h2>Account updates</h2>
      {items.some(item=>item.unread)&&<button className="link" disabled={busy} onClick={()=>void run(markRead)}>Mark all read</button>}</div>
      {!items.length&&<p className="muted">{busy?'Loading updates…':'No account updates yet.'}</p>}
      {items.map(item=>item.target?<button className="item" aria-pressed={item.id===selected} key={item.id} onClick={()=>void run(()=>open(item))}>
        <span className="event-icon"><Bell size={16}/></span><span className="notification-message">{item.text}{item.unread&&<small>New</small>}</span><ChevronRight size={16}/>
      </button>:<div className="item" key={item.id}><span className="event-icon"><Bell size={16}/></span><span className="notification-message">{item.text}{item.unread&&<small>New</small>}</span></div>)}
      {next!==null&&<button disabled={busy} onClick={()=>void run(()=>load(next))}>More updates</button>}
    </section>
  </>;
}
