import React, {useLayoutEffect,useRef} from 'react';
import {AbsoluteFill,Composition,registerRoot,random,useCurrentFrame,useVideoConfig} from 'remotion';

type Cue={id:number;en:string;zh:string;kw:string;start:number;end:number};
type Props={cues:Cue[]};
const clamp=(x:number)=>Math.min(1,Math.max(0,x));
const ease=(x:number)=>1-(1-clamp(x))**3;
const bell=(x:number,s:number)=>Math.exp(-((x/s)**2));
const cn='"PingFang SC", "Hiragino Sans GB", sans-serif';
const en='"Arial Rounded MT Bold", "Trebuchet MS", sans-serif';
const ink='#17152b',ivory='#fffaf0',yellow='#ffdb58';
const stars=Array.from({length:330},(_,i)=>Array.from({length:7},(_,j)=>random('winter-'+i+'-'+j)));
const twoPi=Math.PI*2;
const cueWords=[19.14,19.93,20.72];
const skies=new Set([11,17,18,19]);
const shinePath='M0 -1 Q.08 -.09 .82 0 Q.086 .066 0 1 Q-.077 .066 -.82 0 Q-.081 -.09 0 -1 Z';
const titleInk='#412323';
const Spark:React.FC<{time:number}>=({time:t})=>{
 const ref=useRef<HTMLCanvasElement>(null);
 useLayoutEffect(()=>{
 const c=ref.current!.getContext('2d')!;
 c.clearRect(0,0,1080,1920);
 const amber='255,174,51',mint='104,242,253',hot='255,249,207';
 const starshape=new Path2D(shinePath);
 function haze(x:number,y:number,r:number,o:number,col=amber,asp=1){
  if(r<.3||o<.005||x<-r||x>1080+r||y<-r*asp||y>1920+r*asp)return;
  c.save();c.translate(x,y);c.scale(1,asp);
  const g=c.createRadialGradient(0,0,0,0,0,r);
  for(const [u,w] of [[0,1],[.15,.71],[.35,.3],[.74,.048],[1,0]])g.addColorStop(u,'rgba('+col+','+clamp(w*o)+')');
  c.fillStyle=g;c.fillRect(-r,-r,2*r,2*r);c.restore();
 }
 function sparkle(x:number,y:number,size:number,o:number,tilt:number,col=amber){
  if(o<.015||size<.2)return;
  haze(x,y,3.34*size,o*.91,col);
  c.save();c.translate(x,y);c.rotate(tilt);c.scale(size*.91,size*1.22);
  c.globalAlpha=clamp(o);c.fillStyle=col===mint?'#e1fcff':'#fff9cf';c.fill(starshape);c.restore();
 }
 function streak(x:number,y:number,u:number,v:number,r:number,opacity:number,col:string){
  if(opacity<.015||r<=0)return;
  if(x < -110||x>1190||y < -150||y>2070)return;
  c.lineCap='round';c.beginPath();c.moveTo(u,v);c.lineTo(x,y);
  c.strokeStyle='rgba('+col+','+clamp(opacity*.35)+')';c.lineWidth=r*3.4;c.stroke();
  c.strokeStyle='rgba('+hot+','+clamp(opacity)+')';c.lineWidth=r;c.stroke();
 }
 function pop(x:number,y:number,at:number,energy:number,hold:number,ring=false){
  const dt=t-at;if(dt<-.14||dt>hold)return;
  const f=clamp(dt/hold);
  const a=bell(dt,.072);
  haze(x,y,596*energy,a*.84);haze(x,y,900*energy,a*.94,hot,.034);
  sparkle(x,y,92*energy*a,a,.11+dt*1.8);
  if(dt<0)return;
  if(ring){
   const u=clamp(dt/.32),r=35+515*(1-(1-u)**2.5);
   c.save();c.translate(x,y);c.rotate(-.181);c.scale(1,.66);
   for (let j=0;j<3;j++){
    c.beginPath();c.arc(0,0,r*(1-j*.044),0,twoPi);
    c.strokeStyle='rgba('+(j===0?hot:j===1?amber:mint)+','+(1-u)**2*(j===0?.89:.6)+')';
    c.lineWidth=(j===0?9:j===1?24:8)*(1.01-u);c.stroke();
   }c.restore();
  }
  for (let j=0;j<Math.floor(177*energy);j++){
   const [theta,vel,w,delay,s,xi,r]=stars[j];
   const p=clamp((f-.105*delay)/.895);if(p<=0)continue;
   const speed=(136+vel*vel*1294)*energy;
   const dist=(q:number)=>speed*(1-(1-q)**(2.7+.75*w));
   const rad=theta*twoPi+xi*.12*f;
   const dx=Math.cos(rad),dy=Math.sin(rad);
   const d=dist(p),d0=dist(clamp(p-.012-.035*r));
   const xx=x+d*dx,yy=y+d*dy+419*p*p*energy-108*p;
   const o=clamp((1-p)*1.8)*(.7+.3*Math.cos(delay*6+24*p));
   if(w>.817)sparkle(xx,yy,(6+23*r)*(1-p*.74),o,s+p,xi<.23?mint:amber);
   else{
    streak(xx,yy,xx-(d-d0)*dx,yy-(d-d0)*dy-6*p,1.3+4*s,o,xi<.19?mint:amber);
    if(s>.53)haze(xx,yy,15+7*s,.8*o,xi<.19?mint:amber);
   }
  }
 }
 // A helix of light curls around the boot. The far half disappears behind the leather.
 function wind(x:number,y:number,phase:number,scale:number,fade:number){
  for(let band=0;band<3;band++){
   const col=band===1?mint:amber;
   const turn=phase*5.52+.056+band*2.39;
   const bead=(u:number)=>{
    const a=turn-u*4.91;
    const z=Math.sin(a),p=1210/(1210-z*139*scale);
    const r=scale*(278+154*u);
    const xx=r*Math.cos(a),yy=(z*(127+51*u)+302*u-154)*scale;
    return {x:x+p*(xx*.934+yy*.357),y:y+p*(yy*.934-xx*.357),z};
   };
   for(let j=0;j<93;j++){
    const u=j/93,b=bead(u),d=bead(u+.011);
    const o=fade*(1-u)**.8*clamp((b.z+.72)*2.2);
    const width=(band===0?6.7:3.5)*(1-u*.77);
    if(o<=.02)continue;
    haze(b.x,b.y,38*scale,.21*o,col);
    streak(b.x,b.y,d.x,d.y,width,o,col);
    if(!j)sparkle(b.x,b.y,32,o,phase*.78,col);
    if(j%3===0){
     const [a,m,r]=stars[88*band+j];
     sparkle(b.x+(a-.5)*107,b.y+(m-.5)*114,3+r*11,o*(.7+.3*Math.cos(phase*29+a*6)),a,col);
    }
   }
  }
 }
 const launch=t<.65?t:t>=18.40&&t<19.05?t-18.40:undefined;
 if(launch!==undefined){
  const isStart=t<1,p=launch/.65;
  if(isStart){
   const x=810+70*p-169*ease((p-.82)/.18), y=1105+47*p;
   haze(288,726,352,bell(p-.05,.47)*.53);
   wind(x,y,p,1+.32*p,clamp((1-p)*4));
   sparkle(854+35*p,1116-31*p,17+51*bell(p-.22,.11),clamp(1.35-p*1.7),-.25+p);
  } else wind(677,660,p,.86,clamp((1-p)*5)*ease(p*5));
  for(let j=0;j<215;j++){
   const [v,w,z,b,r,h,rr]=stars[j];
   const f=(z+p*(.91+.37*w))%1;
   const m=f*f,ang=v*twoPi;
   const dx=873*Math.cos(ang),dy=1220*Math.sin(ang);
   const sx=523+m*dx,sy=961+m*dy,o=clamp((f-.31)*3)*clamp(8*(1-f));
   const l=(.014+.148*r+.102*p)*f;
   if(b>.80)sparkle(sx,sy,3+15*m,o,h+p,rr>.7?mint:amber);
   else streak(sx,sy,sx-l*dx,sy-l*dy,1.6+4.2*m*rr,o*.81,rr>.76?mint:amber);
  }
 }
 if(t<1.64){
  pop(654,827,.658,1.02,.91,true);
  if(t>.74&&t<1.55){
   const p=(t-.74)/.81, x=666-33*p,y=817+17*p;
   sparkle(x,y,43*bell(p-.455,.15),.99,-.4+p);
  }
 }
 if(t>2.3&&t<3.15){
  const p=(t-2.3)/.85;
  c.save();c.translate(519,1171);c.rotate(-.85);
  for(const a of [-.39,0,.39]){
   const f=clamp(p*4),r=174+42*p,gap=63*ease(f)*clamp((1-p)*2.2);
   c.rotate(a);streak(0,-r,0,-r-gap,11,clamp((1-p)*2),amber);c.rotate(-a);
  }c.restore();
 }
 if((t>4.06&&t<5.4)||(t>27.53&&t<29.16)){
  const open=t<8;
  for(const [x,y,z,v,w] of stars.slice(0,open?157:88)){
   const f=open?(z+(t-4.0)*(.66+w*.49))%1:z;
   const a=open?548+(x-.5)*2477*f*f:1150*x-56+43*Math.sin(w*20+t);
   const b=open?1050+(y-.5)*3690*f*f:((2300*y+t*(124+v*166))%2300)-95;
   const al=open?clamp(f*3)*clamp((1-f)*6):.84;
   haze(a,b,5+25*f*v,al*.84,'224,249,255');
   if(w<.77)streak(a,b,open?a-(a-548)*.040:a+1,open?b-(b-1050)*.040:b-3,1+6.3*f*v,al,'234,247,255');
  }
 }
 if(t>19.05&&t<21.6){
  cueWords.forEach((instant,i)=>{
   const d=t-instant,x=[161,549,904][i],y=[1273,1233,1254][i];
   const al=bell(d-.117,.143);
   haze(x,y,183,al*.77);sparkle(x,y,72*al,al,-.32+2.8*d);
   for(let j=0;j<11&&d>=0&&d<.49;j++){
    const a=j*2.401,r=(53+stars[j][1]*77)*ease(d*2.5);
    sparkle(x+r*Math.cos(a),y+r*Math.sin(a),12*clamp(1-d/.5),.93,a);
   }
  });
 }
 for(const [at,x,y,e,d] of [[4.18,546,1543,.91,.46],[5.36,625,1071,.42,.36],[17.35,802,682,.48,.49],[19.042,537,869,.68,.48],[25.55,565,1498,.82,.73],[26.19,534,1272,.55,.53],[29.13,485,1109,.55,.43],[32.56,518,980,.47,.46],[34.95,505,1512,.64,.51]])pop(x,y,at,e,d);
 const edge=[.64,4.19,5.34,19.04,26.2,29.15,34.99].reduce((v,x)=>Math.max(v,bell(t-x,.055)),0);
 if(edge>.003){c.fillStyle='rgba(255,225,160,'+edge*.37+')';c.fillRect(0,0,1080,1920);}
 if(t>34.48){
  const f=(t-34.48)/.52;
  wind(580+217*f,1460-354*f,f-1,1.24-f*.24,ease(f));
 }
 },[t]);
 return <canvas ref={ref} width={1080} height={1920} style={{position:'absolute',inset:0}}/>;
};
const Headline:React.FC<{t:number}>=({t})=>{
 const al=clamp((1.87-t)/.22);
 const zoom=1+.065*bell(t-.664,.096)+.035*bell(t-.13,.1);
 return <AbsoluteFill style={{opacity:al,background:'linear-gradient(180deg,rgba(21,11,29,.16),rgba(16,10,32,.32) 15%,transparent 33%)'}}>
 <div style={{position:'absolute',top:212,left:0,width:'100%',textAlign:'center',fontFamily:cn,fontWeight:900,fontSize:119,letterSpacing:1,color:ivory,WebkitTextStroke:'14px '+titleInk,paintOrder:'stroke fill',textShadow:'0px 9px 0px '+titleInk+',0px 14px 14px #2e101ce0',transform:'rotate(-3deg) scale('+zoom+')',whiteSpace:'nowrap'}}>
  谁的<span style={{color:'#ffdc6d',fontSize:137}}>小红靴</span><span style={{fontFamily:en,fontWeight:500,fontSize:146,display:'inline-block',marginLeft:9,transform:'rotate(9deg)'}}>?</span>
 </div>
 </AbsoluteFill>;
};
function width(line:string){
 const g=document.createElement('canvas').getContext('2d')!;
 g.font='100px '+en;return g.measureText(line).width/100;
}
const Caption:React.FC<{s:Cue,t:number}>=({s,t})=>{
 const n=s.id,p=t-s.start,high=skies.has(n)||t>=27.55&&t<29.15;
 const a=clamp((p+.045)*22)*clamp((s.end-t+.013)*16);
 const line=s.en.split('\n'),words=s.kw.toLowerCase().split(' ');
 const fontSize=Math.floor(Math.min(n===25||n===22||n===23?106:line.length===1?94:79,900/Math.max(...line.map(width))));
 const bg=high?'linear-gradient(180deg,rgba(15,11,30,.54), transparent 38%)':n===15?'linear-gradient(180deg,transparent 37%,rgba(26,18,30,.44) 55%,transparent 68%)':'linear-gradient(0deg,rgba(21,17,31,.43),rgba(28,10,29,.49) 22%,transparent 42%)';
 return <AbsoluteFill style={{opacity:a,background:bg}}>
 <div style={{position:'absolute',bottom:high?1493:n===15?718:342,left:8,right:22,textAlign:'center',transform:'translateY('+13*(1-ease(p/.15))+'px)'}}>
 {n===25?<div style={{display:'inline-flex',alignItems:'center',gap:19,background:'#0d3e3ef2',color:ivory,fontFamily:cn,fontSize:42,fontWeight:700,letterSpacing:2,borderRadius:80,border:'4px solid #ffd880',marginBottom:30,padding:'11px 36px',boxShadow:'0 5px 13px #171029'}}>轮到你啦
   <svg width={130} height={42} viewBox="0 0 130 42">{[0,1,2].map(m=><path key={m} d={shinePath} fill={p<.51*(m+1)?'#ffda66':'#61837b'} transform={'translate('+(20+m*44)+' 21) scale(16 19)'}/>)}</svg></div>:null}
 {line.map((l,i)=><div key={i} style={{fontFamily:en,fontSize,lineHeight:1.17,fontWeight:400,whiteSpace:'nowrap',WebkitTextStroke:'11px '+ink,paintOrder:'stroke fill',textShadow:'0 7px 0 '+ink+',0 9px 14px #140d21'}}>
  {l.split(' ').map((word,j)=>{
   const text=word.toLowerCase().replace(/[.,!?…]/g,'');
   const emph=n===16?t>=cueWords[j]:words.includes(text)||word.includes('___');
   const at=n===16?cueWords[j]:n===23?33.6:n===2?2.985:n===1?1.79:-9;
   const scale=emph?1+.081*bell(t-at-.058,.105):1;
   return <React.Fragment key={j}>{j?' ':''}<span style={{display:'inline-block',color:emph?yellow:ivory,transform:'scale('+scale+')'}}>{word}</span></React.Fragment>;
  })}
 </div>)}
 <div style={{fontFamily:cn,fontSize:49,fontWeight:650,lineHeight:1.31,letterSpacing:1.4,color:ivory,whiteSpace:'nowrap',marginTop:16,WebkitTextStroke:'7px '+ink,paintOrder:'stroke fill',textShadow:'0 5px 0 '+ink+',0 6px 8px #181025'}}>{s.zh}</div>
 </div></AbsoluteFill>;
};
const Ending:React.FC<{t:number}>=({t})=>{
 const entry=ease((t-32.84)/.25);
 return <div style={{position:'absolute',top:210,left:120,right:120,textAlign:'center',opacity:entry*clamp((34.98-t)/.16),transform:'translateY('+(entry-1)*33+'px)',background:'#0d3938f5',boxShadow:'0 6px 18px #21162d94',borderRadius:75,border:'4px solid #fdd387',padding:'17px 15px',fontFamily:cn,fontSize:45,letterSpacing:1.2,fontWeight:700,color:ivory}}>
  评论区留书名，<span style={{color:'#ffdc74'}}>随机抽下一本</span>
 </div>;
};
const Film:React.FC<Props>=({cues})=>{
 const t=useCurrentFrame()/useVideoConfig().fps;
 const s=cues.find(q=>q.start<=t&&t<q.end);
 const fx=t<5.95||(t>=17&&t<21.61)||(t>25.38&&t<30)||(t>32.36);
 return <AbsoluteFill>
  {fx?<Spark time={t}/>:null}
  {t<1.87?<Headline t={t}/>:null}
  {s?<Caption s={s} t={t}/>:null}
  {t>=32.84?<Ending t={t}/>:null}
 </AbsoluteFill>
};
const Root=()=><Composition id="Spark35" component={Film} width={1080} height={1920} fps={60} durationInFrames={2100} defaultProps={{cues:[] as Cue[]}}/>;
registerRoot(Root);
