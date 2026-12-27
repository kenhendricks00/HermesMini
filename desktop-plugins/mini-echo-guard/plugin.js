export default {
 id:'mini-echo-guard', name:'MiniToo Echo Guard',
 description:'Skip only the optional raw talk-over tap for GPT Live on Divoom Audio.',
 register(ctx){
  const md=navigator.mediaDevices, original=md?.getUserMedia;
  if(!original)return;
  const old=Object.getOwnPropertyDescriptor(md,'getUserMedia');
  let last=null,active=true;
  function guarded(options){
   const a=options?.audio;
   if(active && a?.autoGainControl===true && a.noiseSuppression===true && !options.video){
    const trace=String(new Error().stack||'');
    if(a.echoCancellation===true && trace.includes('helpers-CPVh16Yl.js:1:23065')){
     return original.apply(this,arguments).then(stream=>{
      const track=stream.getAudioTracks()[0];
      last=track?.label?.includes('Divoom Audio') && track.getSettings?.().echoCancellation===true ? track : null;
      queueMicrotask(()=>queueMicrotask(()=>{last=null}));
      return stream;
     });
    }
    if(a.echoCancellation===false && last?.readyState==='live' && trace.includes('helpers-CPVh16Yl.js:1:14513') && trace.includes('helpers-CPVh16Yl.js:1:23274')){
     last=null;console.warn('[mini-echo-guard] skipped local interruption tap');
     return Promise.reject(new Error('Optional talk-over tap unavailable'));
    }
   }
   return original.apply(this,arguments);
  }
  md.getUserMedia=guarded;
  ctx.onDispose(()=>{active=false;last=null;if(md.getUserMedia===guarded){if(old)Object.defineProperty(md,'getUserMedia',old);else delete md.getUserMedia;}});
  if(md.getUserMedia===guarded)console.warn('[mini-echo-guard] ready');
 }
};