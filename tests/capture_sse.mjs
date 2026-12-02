import http from 'http'
const CID = '20835792401363755'
function post(path,body){return new Promise((res,rej)=>{const b=JSON.stringify(body);const req=http.request({host:'127.0.0.1',port:8900,path,method:'POST',headers:{'Content-Type':'application/json','Content-Length':Buffer.byteLength(b)}},r=>{let d='';r.on('data',c=>d+=c);r.on('end',()=>res(d));});req.on('error',rej);req.write(b);req.end();})}
const sseReq = http.get({host:'127.0.0.1',port:8900,path:'/_acp/'+CID}, r=>{
  let buf=''
  r.on('data',c=>{
    buf+=c
    let idx
    while((idx=buf.indexOf('\n'))>=0){
      const line=buf.slice(0,idx).trim(); buf=buf.slice(idx+1)
      if(line.startsWith('data:')){
        const payload=line.slice(5).trim()
        if(payload){ try{ const o=JSON.parse(payload); const u=o.params&&o.params.update; const m=o.params&&o.params.method
          if(u&&u.sessionUpdate==='tool_call'){ console.log('TOOL_CALL EVENT:', JSON.stringify(u)) }
          else if(u){ console.log('EVENT:', u.sessionUpdate, u.messageId||'', (u.toolName||'')) }
        }catch(e){ console.log('PARSE-ERR:', payload.slice(0,120)) } }
      }
    }
  })
  setTimeout(()=>{ console.log('=== done capturing ==='); sseReq.destroy(); process.exit(0) }, 4500)
})
await post('/_acp/'+CID, {jsonrpc:'2.0',id:0,method:'initialize',params:{protocolVersion:1}})
await new Promise(r=>setTimeout(r,300))
await post('/_acp/'+CID, {jsonrpc:'2.0',id:1,method:'session/load',params:{sessionId:CID}})
console.log('handshake done')
