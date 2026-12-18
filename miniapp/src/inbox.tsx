import {Announcements} from './announcements';
import {useEffect, useState} from 'react';
import {AdminBalances} from './admin-balances';

type Api = <T>(path:string, options?:RequestInit)=>Promise<T>;
type Ticket = {id:number;summary:string;status:string;request_id:number|null};
type Thread = {id:number;status:string;request_id:number|null;messages:{id:number;staff:boolean;body:string;created:string}[]};
type MoneyRequest = {id:number;kind:string;network:string;amount:string|null;confirmed_amount:string|null;address:string;txid:string|null;telegram_name:string|null;user_id:number};
type Overview = {requests:MoneyRequest[];identity:{id:number;full_name:string;user_id:number}[];support:Ticket[];counts:Record<string,number>};
const categories = [['deposit','📥 Deposits'],['withdrawal','📤 Withdrawals'],['identity','🪪 Identity'],['support','💬 Support'],['balances','💰 Balances'],['announcements','📣 Announcements']];
const explorers:Record<string,string>={BTC:'https://blockstream.info/tx/',ETH:'https://etherscan.io/tx/',BSC:'https://bscscan.com/tx/'};
const send=(body:unknown)=>({method:'POST',body:JSON.stringify(body)});

export function LinkedInbox({api,admin,requestId,initialTicket}: {api:Api;admin:boolean;requestId?:number;initialTicket?:number}){
  const [overview,setOverview]=useState<Overview>(),[tickets,setTickets]=useState<Ticket[]>([]);
  const [selected,setSelected]=useState<MoneyRequest>(),[thread,setThread]=useState<Thread>();
  const [queue,setQueue]=useState('deposit'),[action,setAction]=useState(''),[message,setMessage]=useState('');
  const [composing,setComposing]=useState(false),[search,setSearch]=useState('');
  const [recipients,setRecipients]=useState<{id:number;telegram_name:string|null;username:string|null}[]>([]);
  const [recipient,setRecipient]=useState<number>();
  const [feedback,setFeedback]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  async function run(task:()=>Promise<void>){
    setBusy(true);setError('');setFeedback('');
    try{await task();}catch(failure){setError(failure instanceof Error?failure.message:'Try again.');}finally{setBusy(false);}
  }
  async function refresh(){
    if(admin)setOverview(await api<Overview>('/api/linked/inbox'));
    else setTickets(await api<Ticket[]>('/api/linked/support'));
  }
  useEffect(()=>{void run(async()=>{
    await refresh();
    if(initialTicket!==undefined)setThread(await api<Thread>('/api/linked/support/'+initialTicket));
  });},[admin,initialTicket]);
  const threadId = thread?.id;
  useEffect(() => {
    if (busy || (admin && queue !== 'support')) return;
    let active = true;
    let pending = false;
    const timer = window.setInterval(async () => {
      if (document.hidden || pending) return;
      pending = true;
      try {
        if (threadId !== undefined) {
          const current = await api<Thread>('/api/linked/support/' + threadId);
          if (active) setThread(previous => previous?.id === threadId ? current : previous);
        } else if (admin) {
          const current = await api<Overview>('/api/linked/inbox');
          if (active) setOverview(current);
        } else {
          const current = await api<Ticket[]>('/api/linked/support');
          if (active) setTickets(current);
        }
      } catch {
        // Let manual refresh report request errors without interrupting an open draft.
      } finally {
        pending = false;
      }
    }, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [api, admin, busy, queue, threadId]);
  const list=admin?overview?.support||[]:tickets;
  const requests=overview?.requests.filter(row=>row.kind===queue)||[];
  async function submitTicket(resolve=false){
    const url='/api/linked/support'+(thread?'/'+thread.id:'');
    setThread(await api<Thread>(url,send({message,resolve,request_id:thread?null:requestId??null})));
    setMessage('');await refresh();setFeedback(resolve?'Ticket resolved.':'Message sent.');
  }
  async function review(){
    if(!selected)return;
    const result=await api<{message:string}>('/api/linked/inbox/requests/'+selected.id,send({action,proof:message}));
    setSelected(undefined);setAction('');setMessage('');await refresh();setFeedback(result.message);
  }
  return <>
    <div className="section-head"><h1>{admin?'Admin inbox':'Live support'}</h1><button disabled={busy} onClick={()=>void run(refresh)}>Refresh</button></div>
    {error&&<p className="alert" role="alert">{error}</p>}{feedback&&<p className="notice" role="status">{feedback}</p>}
    {admin&&<div className="inbox-tabs">{categories.map(([id,label])=><button key={id} aria-pressed={queue===id} onClick={()=>{setQueue(id);setComposing(false);setSelected(undefined);setThread(undefined);setMessage('');setAction('');}}>{label}{id!=='balances'&&id!=='announcements'&&<b>{overview?.counts[id]||0}</b>}</button>)}</div>}
    {admin&&queue==='announcements'&&<Announcements api={api}/>}
    {admin&&queue==='balances'&&<AdminBalances api={api}/>}
    {admin&&(queue==='deposit'||queue==='withdrawal')&&<section className="card">
      <h2>Pending {queue==='deposit'?'deposits':'withdrawals'}</h2>
      {requests.map(r=><button className="item" key={r.id} onClick={()=>{setSelected(r);setMessage('');setAction('');}}><span><b>#{r.id} · {r.telegram_name||r.user_id}</b><small>{r.network} · {r.confirmed_amount?'Confirmed on-chain':queue==='deposit'?'Awaiting verification or attribution':'Awaiting payout'}</small></span></button>)}
      {overview&&!requests.length&&<p className="muted">No requests waiting.</p>}
      {selected&&<div className="receipt"><h3>Request #{selected.id}</h3><dl><dt>Account</dt><dd>{selected.user_id}</dd><dt>Network</dt><dd>{selected.network}</dd><dt>Amount</dt><dd>{selected.amount||selected.confirmed_amount||'Awaiting verification'}</dd><dt>Wallet</dt><dd>{selected.address}</dd></dl>
        {selected.txid&&explorers[selected.network]&&<p><a href={explorers[selected.network]+selected.txid} target="_blank" rel="noreferrer">View transaction on-chain</a></p>}
        <div className="quick"><button onClick={()=>{setMessage('');setAction(queue==='deposit'?'credit':'paid');}}>{queue==='deposit'?'Credit deposit':'Record payout'}</button><button onClick={()=>{setMessage('');setAction('reject');}}>Decline</button></div>
        {action&&<form onSubmit={e=>{e.preventDefault();void run(review);}}><label>{action==='credit'?'Reference matching the transfer to this customer':action==='paid'?'Transaction ID for the payout already sent':'Reason for declining'}<input value={message} onChange={e=>setMessage(e.target.value)} maxLength={200} required/></label><button className="primary" disabled={busy}>Confirm {action==='paid'?'payout record':action==='credit'?'credit':'decline'}</button></form>}
      </div>}
    </section>}
    {admin&&queue==='identity'&&<section className="card"><h2>Pending identity reviews</h2>
      {overview?.identity.map(r=><div className="item" key={r.id}><span><b>{r.full_name}</b><small>Review #{r.id} · Account {r.user_id}</small></span></div>)}
      {overview&&!overview.identity.length&&<p className="muted">No identity reviews waiting.</p>}
      <p className="muted">Open the ID message in the admin Telegram chat to view the document and decide.</p><a href="https://t.me/Cloudkeyssbot">Open Telegram bot</a>
    </section>}
    {(!admin||queue==='support')&&<section className="card"><h2>{admin?'Support conversations':'Your conversations'}</h2>
      {admin&&<button onClick={()=>{setComposing(!composing);setThread(undefined);setRecipient(undefined);setMessage('');if(!composing)void run(async()=>setRecipients(await api('/api/linked/inbox/users')));}}>New message</button>}
      {admin&&composing&&<>
        <form onSubmit={e=>{e.preventDefault();void run(async()=>{setRecipient(undefined);setRecipients(await api('/api/linked/inbox/users?q='+encodeURIComponent(search)));});}}>
          <label>Find a user<input value={search} maxLength={100} onChange={e=>setSearch(e.target.value)} placeholder="Name, username, or Telegram ID"/></label><button disabled={busy}>Search</button>
        </form>
        {recipients.map(person=><button className="item" key={person.id} aria-pressed={recipient===person.id} onClick={()=>setRecipient(person.id)}>
          <span><b>{recipient===person.id?'✓ ':''}{person.telegram_name||'Telegram user'}</b><small>{person.username?'@'+person.username+' · ':''}{person.id}</small></span>
        </button>)}
        {recipient!==undefined&&<form onSubmit={e=>{e.preventDefault();void run(async()=>{
          const created=await api<Thread>('/api/linked/inbox/messages',send({user_id:recipient,message}));
          setThread(created);setComposing(false);setMessage('');await refresh();setFeedback('Message sent.');
        });}}><label>Private message<textarea required maxLength={1500} value={message} onChange={e=>setMessage(e.target.value)}/></label><button className="primary" disabled={busy}>Send message</button></form>}
      </>}

      {list.map(t=><button className="item" key={t.id} onClick={()=>void run(async()=>{setComposing(false);setMessage('');setThread(await api<Thread>('/api/linked/support/'+t.id));})}><span><b>#{t.id} · {t.summary}</b><small>{t.status}{t.request_id?' · Request #'+t.request_id:''}</small></span></button>)}
      {!list.length&&<p className="muted">No conversations yet.</p>}
      {thread&&<><h3>Ticket #{thread.id} · {thread.status}</h3>{thread.messages.map(m=><div key={m.id} className="receipt"><small>{m.staff?'Staff':admin?'Customer':'You'} · {m.created} UTC</small><p>{m.body}</p></div>)}</>}
      {thread?.status!=='resolved'&&(!admin||thread)&&<form onSubmit={e=>{e.preventDefault();void run(()=>submitTicket());}}>
        {!thread&&requestId&&<p>About request #{requestId}</p>}<label>{thread?'Reply':'New support message'}<textarea required maxLength={1500} value={message} onChange={e=>setMessage(e.target.value)}/></label>
        <div className="quick"><button className="primary" disabled={busy}>{thread?'Send reply':'Open ticket'}</button>{admin&&thread&&<button type="button" disabled={busy||message.trim().length<2} onClick={()=>void run(()=>submitTicket(true))}>Reply and resolve</button>}</div></form>}
      {!admin&&thread&&<button onClick={()=>{setThread(undefined);setMessage('');}}>New ticket</button>}
    </section>}
  </>;
}

export function SupportPreview({api, open}: {api: Api; open: (id?: number) => void}) {
  const [preview, setPreview] = useState<{ticket: Ticket; message?: Thread['messages'][number]}>();
  useEffect(() => {
    let active = true;
    let pending = false;
    async function refreshPreview() {
      if (document.hidden || pending) return;
      pending = true;
      try {
        const tickets = await api<Ticket[]>('/api/linked/support');
        const ticket = tickets.find(item => item.status === 'open') ?? tickets[0];
        const thread = ticket ? await api<Thread>('/api/linked/support/' + ticket.id) : undefined;
        if (active) setPreview(ticket ? {ticket, message: thread?.messages.slice(-1)[0]} : undefined);
      } catch {
        // The support screen still provides manual access if background refresh fails.
      } finally {
        pending = false;
      }
    }
    void refreshPreview();
    const timer = window.setInterval(refreshPreview, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, [api]);
  return <section className="card">
    <div className="section-head"><h2>💬 Live support</h2>
      <button onClick={() => open(preview?.ticket.id)}>{preview ? 'Open chat' : 'Contact support'}</button>
    </div>
    {preview?.message && <p style={{overflowWrap: 'anywhere'}}>
      <b>{preview.message.staff ? 'Support' : 'You'}</b> · {preview.message.body.slice(0, 120)}
      {preview.message.body.length > 120 ? '…' : ''}
    </p>}
  </section>;
}
