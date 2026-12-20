import React, {useLayoutEffect, useRef} from "react";
import {AbsoluteFill, Composition, Img, random, registerRoot, staticFile, useCurrentFrame, useVideoConfig} from "remotion";

// Standalone entry. The picture plate and sound are conformed separately.
// A clean alpha pass allows edits to the camera and performances without re-typesetting.
type Cue = {id:number;start:number;end:number;enter:number;exit:number;en:string;zh:string;kw:string};
type Props = {mode: string; cues: Cue[]};
const unit = (t:number) => Math.min(1,Math.max(0,t));
const ease = (t:number) => 1-(1-unit(t))**3;
const pulse = (t:number,d:number) => Math.exp(-((t/d)**2));
const warm = '#ffe28a';
const cream = '#fff9e9';
const round = '"Arial Rounded MT Bold","Trebuchet MS",Arial,sans-serif';
const song = '"Songti SC","STSong",serif';
const han = '"PingFang SC","Hiragino Sans GB",sans-serif';
const ink = '#17142a';
const glint = 'M0 -1 Q.07 -.10 .77 0 Q.07 .08 0 1 Q-.08 .08 -.77 0 Q-.07 -.08 0 -1';
const gold = '#ffcd61';
const puffs = Array.from({length:170},(_,n)=>[0,1,2,3,4,5].map(m=>random(n+'seed'+m)));
const Magic:React.FC<{t:number,k:number}> = ({t,k})=>{
 const ref=useRef<HTMLCanvasElement>(null);
 useLayoutEffect(()=>{
  const ctx=ref.current!.getContext('2d')!;
  ctx.clearRect(0,0,1080,1920);
  const star=new Path2D(glint);
  const haze=(x:number,y:number,r:number,a:number,c='255,188,65')=>{
    if(a<.003 || r<.1)return;
    const g=ctx.createRadialGradient(x,y,0,x,y,r);
    g.addColorStop(0,'rgba('+c+','+unit(a)+')');
    g.addColorStop(.28,'rgba('+c+','+unit(.45*a)+')');
    g.addColorStop(1,'rgba('+c+',0)');ctx.fillStyle=g;ctx.fillRect(x-r,y-r,r*2,r*2);
  }
  const sparkle=(x:number,y:number,s:number,a:number,angle:number)=>{
   if(a<.02 || s<.3)return;
   haze(x,y,s*2.5,a*.62);
   ctx.save();ctx.translate(x,y);ctx.rotate(angle);ctx.scale(s*.86,s*1.25);
   ctx.globalAlpha=unit(a);ctx.fillStyle='#fff7c6';ctx.fill(star);ctx.restore();
  };
  if (k===16) {
   for(const [at,x,y] of [[56.68,155,1272],[57.467,541,1236],[58.264,916,1251]]) {
     const d=t-at, lit=pulse(d-.115,.145);
     haze(x,y,141,lit*.63);
     sparkle(x,y,66*lit,lit,-.39+d*2.6);
     for(let j=0;j<7;j++) {
       const a=j*.897+1.33, r=102*ease(d/.51);
       if(d>0 && d<.51) sparkle(x+r*Math.cos(a),y+r*Math.sin(a),9*(1-d/.55),unit(1-d/.5),a);
     }
   }
  }
  const snow = k===3||k===4||k===20;
  if (snow) {
   for(const [x,y,z,u,v] of puffs.slice(0,k===3?115:61)){
    const f = k===3 ? .05+((z+(t-6)*(.39+u*.19))%1)**2: z;
    const dx=k===3 ? (x-.5)*2300*f : (x-.5)*1320+55*Math.sin(t*1.9+u*30);
    const dy=k===3 ? (y-.5)*3400*f : ((y*2350+t*(60+z*165))%2350)-1175;
    const size=(1+5*v)*(.7+f);
    const al=k===3?unit(f*4)*unit((1.05-f)*4):1;
    haze(540+dx,912+dy,size*2.4,al*.76,'247,252,255');
    if(z<.7){ctx.beginPath();ctx.arc(540+dx,912+dy,size*.6,0,7);ctx.fillStyle='rgba(255,255,255,'+.7*al+')';ctx.fill();}
   }
  }
  // Travelling star for the gold studs, then bursts through the picture plane.
  const magic=[[0.07,330,750,1.05],[1.02,645,834,.92],[5.91,554,1560,.96],[8.88,587,895,.85],[21.18,477,1290,.5],[38.99,397,971,.39],[54.12,777,693,.62],[56.46,575,878,1.04],[65.5,550,1478,.82],[66.09,500,1150,.56],[72.96,493,848,.63],[75.93,518,989,.49],[89.53,554,1598,.55]];
  for(const [at,x,y,gain] of magic){
    const dt=t-at;
    if(dt<-.34 || dt>1.19) continue;
    const f=unit(dt/.98);
    const a=unit((1-f)*1.62)*gain;
    haze(x,y,680*gain,pulse(dt,.155)*.58);
    sparkle(x,y,(45+157*pulse(dt,.077))*gain,pulse(dt,.215),dt*.8);
    if(dt<0)continue;
    for(const [u,v,w,r,b,h] of puffs.slice(0,Math.floor(gain*142))){
      const angle=u*6.283;
      const d=18+(220+1145*v*v)*gain*(1-(1-f)**(1.35+2*r));
      const xx=x+d*Math.cos(angle)+43*Math.sin(f*6+w*7)*f;
      const yy=y+d*Math.sin(angle)+f*f*182-89*f;
      const brightness=a*(.58+.42*Math.cos(f*17+h*5));
      if(xx< -35||yy< -35||xx>1115||yy>1955) continue;
      if(w>.8)sparkle(xx,yy,(7+23*h)*a,brightness,r+f);
      else {haze(xx,yy,6+b*16,brightness);ctx.fillStyle='rgba(255,245,195,'+brightness+')';ctx.beginPath();ctx.arc(xx,yy,1+4*r,0,7);ctx.fill();}
    }
  }
  // Narrow pearlescent streaks drawing the two edges of the book into the portal.
  if((t>5.44&&t<6.84)||(t>64.58&&t<66.05)){
    const p=t>10?(t-64.58)/1.47:(t-5.44)/1.4;
    for(const side of [-1,1]) {
     for(let j=0;j<60;j++) {
      const q=unit(p-j*.005),x=540+side*711*Math.sin(q*3.05),y=1614-1400*q+140*Math.sin(q*6.4);
      const a=(1-j/60)*unit((1-p)*4)*unit(p*10);
      haze(x,y,17,a*.47);
      if(j%3===0)sparkle(x+10*Math.cos(j),y+22*Math.sin(j),j===0?48:8,a,j/20);
     }
    }
  }
  const flash=[.989,6.008,9.0,21,56.46,65.96,73].reduce((o,cut)=>Math.max(o,pulse(t-cut,cut===21?.14:.082)),0);
  if(flash>.004){ctx.fillStyle='rgba(255,234,181,'+flash*.51+')';ctx.fillRect(0,0,1080,1920);}
 },[t,k]);
 return <canvas ref={ref} width={1080} height={1920} style={{position:'absolute',inset:0}}/>;
};
const Scrollwork:React.FC=()=>(
 <svg width="630" height="78" viewBox="-315 -39 630 78" style={{display:'block',margin:'0 auto',overflow:'visible'}}>
   {[-1,1].map(r=><g key={r} transform={'scale('+r+',1)'} fill={warm}>
     <path d="M40 6 C92 13 145 -3 197 2 C231 5 256 7 301 3 C200 16 139 3 98 11 Q63 15 40 6"/>
     <path d="M124 7 Q77 3 65 -12 Q101 -13 124 7 M72 10 Q67 23 45 23 Q56 9 72 10 M198 3 Q174 -10 152 -7 Q170 5 198 3"/>
     <circle cx={33} cy={4} r={3.6}/><circle cx={311} cy={2} r={2.6}/>
   </g>)}
   <path d={glint} transform="scale(32 34)" fill={warm}/>
 </svg>);
const Titles:React.FC<{t:number}> = ({t})=>{
 const p=ease((t-9.05)/.54), out=unit((11.96-t)/.32);
 return <AbsoluteFill style={{textAlign:'center',opacity:p*out,background:'linear-gradient(180deg,rgba(15,13,40,.18),rgba(15,16,38,.61) 21%,transparent 43%)'}}>
   <div style={{position:'absolute',top:530,left:0,right:0,transform:'translateY('+(1-p)*27+'px)',filter:'drop-shadow(0 5px 10px #110c25)'}}>
    <Scrollwork/>
    <div style={{color:cream,fontSize:113,lineHeight:1.26,letterSpacing:6,fontWeight:900,fontFamily:song,textShadow:'0 4px 0 #753d22, 0 0 19px #461709'}}>小精灵和鞋匠</div>
    <div style={{color:warm,fontFamily:'Georgia',fontStyle:'italic',fontSize:53,marginTop:14}}>The Elves and the Shoemaker</div>
   </div>
 </AbsoluteFill>;
};
const enWidth=(s:string)=>{
 const ctx=document.createElement('canvas').getContext('2d')!;
 ctx.font='100px '+round;
 return ctx.measureText(s).width/100;
};
const Echo:React.FC<{t:number,s:Cue}>=({t,s})=>{
 const start=s.id===22?78.5:83;
 const reply=t>=start;
 const p=unit((t-start)/(s.end-start));
 const label=reply?'轮到你啦':s.id===22?'跟蓝豆问':'跟小满答';
 const c=reply?'#ffd76c':cream;
 return <div style={{position:'absolute',left:0,right:0,bottom:575,display:'flex',justifyContent:'center',opacity:ease((t-s.start)/.16)}}>
   <div style={{width:375,height:100,position:'relative',borderRadius:55,background:'#143f40f5',border:'4px solid #ffda88',boxShadow:'0 6px 16px #21112ca0',display:'flex',alignItems:'center',justifyContent:'center',gap:23,transform:'scale('+(1+.056*pulse(t-start,.15))+')'}}>
    <svg width="59" height="56" viewBox="0 0 59 56">
     {[0,1,2,3,4].map(i=><rect key={i} width={6} rx={3} x={3+11*i} y={28-([10,16,24,16,10][i])*(.72+.28*Math.cos(t*14+i))} height={2*([10,16,24,16,10][i])*(.72+.28*Math.cos(t*14+i))} fill={c}/>)}
    </svg>
    <div style={{fontFamily:han,color:c,fontSize:42,fontWeight:700,letterSpacing:3}}>{label}</div>
   </div>
   {reply&&<div style={{position:'absolute',top:340,width:500,height:9,borderRadius:6,background:'#fff9e952'}}>
     <div style={{width:(100*p)+'%',height:'100%',borderRadius:6,background:gold,position:'relative'}}>
      <svg width="58" height="58" viewBox="-1 -1 2 2" style={{position:'absolute',right:-29,top:-24,filter:'drop-shadow(0px 1px 6px #ffb247)'}}><path d={glint} fill="#fffacb"/></svg>
     </div>
   </div>}
 </div>;
};
const Invitation:React.FC<{t:number}>=({t})=>{
 const u=ease((t-86.5)/.43);
 return <div style={{position:'absolute',top:223,left:148,right:148,height:105,display:'flex',justifyContent:'center',alignItems:'center',borderRadius:60,border:'4px solid #fbd298',background:'#123e3df2',boxShadow:'0 6px 15px #18111ed0',opacity:u,transform:'translateY('+(-45+u*45)+'px)',color:cream,fontFamily:han,fontSize:44,fontWeight:650,letterSpacing:2}}>
    <svg width="78" height="54" viewBox="0 0 78 54"><path d="M32 48C24 40 16 41 4 41V6Q25 5 32 13Q42 5 60 6V41Q41 41 32 48Z M32 13V47" fill="none" stroke={warm} strokeWidth="4" strokeLinejoin="round"/></svg>
    <span>评论区留书名，<span style={{color:warm}}>随机抽下一本</span></span>
  </div>;
};
const Subtitles:React.FC<{t:number,s:Cue}>=({t,s})=>{
 const end=s.exit;
 const echo=s.id===22||s.id===23;
 const a=unit((t-s.enter+.02)/.08)*unit((end-t)/.082);
 const lines=s.en.split('\n');
 const size=Math.min(echo?105:lines.length===1?91:77,Math.floor(900/Math.max(...lines.map(enWidth))));
 const accent=s.kw.toLowerCase().split(' ');
 const count=s.id===16;
 const high=[11,17,18,19,20].includes(s.id);
 return <AbsoluteFill style={{opacity:a}}>
   <div style={{position:'absolute',inset:0,background:s.id===15?'linear-gradient(180deg,transparent 37%,rgba(25,16,24,.4) 55%,transparent 68%)':high?'linear-gradient(180deg,rgba(14,10,25,.5),transparent 42%)':'linear-gradient(0deg,rgba(19,14,32,.33),rgba(21,14,30,.48) 22%, transparent 43%)'}}/>
   <div style={{position:'absolute',bottom:s.id===20?1528:high?1500:s.id===15?716:echo?339:354,left:5,right:20,transform:'translateY('+(14*(1-ease((t-s.enter)/.21)))+'px)',textAlign:'center'}}>
    {lines.map((line,i)=><div key={line} style={{fontFamily:round,fontSize:size,lineHeight:1.15,whiteSpace:'nowrap',fontWeight:400,letterSpacing:0,WebkitTextStroke:'10px '+ink,paintOrder:'stroke fill',textShadow:'0 7px 0 '+ink+',0 9px 12px #17132aac'}}>
      {line.split(' ').map((word,j)=>{
        const highlighted=accent.includes(word.toLowerCase().replace(/[,.!?…]/g,''));
        const hit=t-[56.68,57.467,58.264][j];
        const pop=count&&hit>=0?.12*pulse(hit-.078,.117):0;
        return <React.Fragment key={j}>{j?' ':null}<span style={{display:'inline-block',color:(count?hit>=0:highlighted)?'#ffdc65':cream,transform:'scale('+(1+pop)+')'}}>{word}</span></React.Fragment>;
      })}
    </div>)}
    <div style={{fontFamily:han,fontSize:49,letterSpacing:2,color:'#fffdf5',fontWeight:650,lineHeight:1.3,marginTop:19,WebkitTextStroke:'7px '+ink,paintOrder:'stroke fill',textShadow:'0 4px 0 '+ink+',0 6px 8px #100e19'}}>{s.zh}</div>
   </div>
   {echo?<Echo t={t} s={s}/>:null}
 </AbsoluteFill>;
};
const Episode:React.FC<Props>=({cues,mode})=>{
 const {fps}=useVideoConfig();
 const t=useCurrentFrame()/fps;
 const s=cues.find((c)=>t>=c.start&&t<c.end);
 if(!s) return null;
 const k=s.id;
 return <AbsoluteFill>
  {mode==='board'?<Img src={staticFile('art/'+String(k).padStart(2,'0')+'.jpg')} style={{width:'100%',height:'100%',objectFit:'cover'}}/>:null}
  {(k<5||k===16||k===20||[21,39,54.12,56.46,65.5,66.09,72.96,75.93,89.53].some(c=>Math.abs(t-c)<1.26)||(t>=5.44&&t<6.84)||(t>=64.58&&t<66.05))?<Magic k={k} t={t}/>:null}
  {k===4?<Titles t={t}/>:null}
  {s.en&&t>=s.enter&&t<s.exit?<Subtitles s={s} t={t}/>:null}
  {k===24?<Invitation t={t}/>:null}
 </AbsoluteFill>;
};
const StoryRoot=()=><Composition id="XiaomanEP01" component={Episode} durationInFrames={5400} height={1920} width={1080} fps={60} defaultProps={{cues:[] as Cue[],mode:'board'}}/>;
registerRoot(StoryRoot);
