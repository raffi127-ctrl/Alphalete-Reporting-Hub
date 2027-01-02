// Shared by both lobby videos: every frame is drawn from the time t alone.
const W=1920,H=1080,BG='#0e0d0b',INK='#f7f4ec',SOFT='#cbc3b0',GOLD='#f0c971',DEEP='#c8a24a',RED='#d23a48';
const cv=document.querySelector('canvas'),x=cv.getContext('2d');
const cl=(v,a=0,b=1)=>Math.min(b,Math.max(a,v)),pr=(t,a,b)=>cl((t-a)/(b-a)),out=p=>1-Math.pow(1-p,3),io=p=>p<.5?4*p*p*p:1-Math.pow(-2*p+2,3)/2,lerp=(a,b,p)=>a+(b-a)*p,back=p=>{const c=1.7;return 1+(c+1)*Math.pow(p-1,3)+c*Math.pow(p-1,2)};
const rnd=s=>{const v=Math.sin(s*127.1+11.7)*43758.5453;return v-Math.floor(v)};
const serif=s=>`400 ${s}px "DM Serif Display"`,sans=(s,w=500)=>`${w} ${s}px Outfit`;
function txt(s,X,Y,font,col,al='left',a=1,halo=0){if(a<=0)return;x.save();x.globalAlpha*=a;x.font=font;x.textAlign=al;x.textBaseline='alphabetic';if(halo){x.lineJoin='round';x.strokeStyle=BG;x.lineWidth=halo;x.strokeText(s,X,Y)}x.fillStyle=col;x.fillText(s,X,Y);x.restore()}
const off=document.createElement('canvas'),o=off.getContext('2d');
// logo art with a light sweep across it; sweep 0..1, reveal 0..1 from the bottom up
function art(img,X,Y,w,a=1,sweep=-1,reveal=1){if(a<=0||reveal<=0)return;const h=w*img.height/img.width;off.width=Math.ceil(w);off.height=Math.ceil(h);o.clearRect(0,0,off.width,off.height);o.drawImage(img,0,0,w,h);
 if(reveal<1){o.globalCompositeOperation='destination-in';const e=h*(1-reveal)*1.18-h*.18,g=o.createLinearGradient(0,e,0,e+h*.18);g.addColorStop(0,'rgba(0,0,0,0)');g.addColorStop(1,'#000');o.fillStyle=g;o.fillRect(0,0,w,h)}
 if(sweep>=0&&sweep<=1){o.globalCompositeOperation='source-atop';const c=lerp(-.4,1.4,sweep)*w,g=o.createLinearGradient(c-w*.16,0,c+w*.16,h*.25);g.addColorStop(0,'rgba(255,248,225,0)');g.addColorStop(.5,'rgba(255,248,225,.85)');g.addColorStop(1,'rgba(255,248,225,0)');o.fillStyle=g;o.fillRect(0,0,w,h)}
 o.globalCompositeOperation='source-over';x.save();x.globalAlpha*=a;x.drawImage(off,X,Y,w,h);x.restore()}
function glow(X,Y,r,col,a){if(!(r>0)||a<=0)return;x.save();x.globalAlpha*=a;const g=x.createRadialGradient(X,Y,0,X,Y,r);g.addColorStop(0,col);g.addColorStop(1,'rgba(0,0,0,0)');x.fillStyle=g;x.fillRect(X-r,Y-r,2*r,2*r);x.restore()}
// full-screen logo that then flies to its home at (hx,hy) with shield width hw
function logo(t,hx,hy,hw,t0=2.5,t1=3.8){const m=io(pr(t,t0,t1)),w0=470*lerp(1.08,1,out(pr(t,0,2.5))),sw=lerp(w0,hw,m),sh=sw*shield.height/shield.width,X=lerp((W-w0)/2,hx,m),Y=lerp(500-w0*shield.height/shield.width/2-40,hy,m),swp=t<t0?pr(t,1.2,2.3):((t-t1)%7)/1.3;
 glow(X+sw/2,Y+sh/2,lerp(620,hw*1.5,m),'rgba(210,58,72,.55)',lerp(out(pr(t,.1,1.6)),.32,m));
 art(shield,X,Y,sw,1,swp,out(pr(t,.15,1.5)));
 const ww=lerp(900,hw*1.42,m),wh=ww*word.height/word.width;art(word,lerp((W-900)/2,hx-hw*.02,m),lerp(842,hy+sh+hw*.1,m),ww,out(pr(t,.9,1.8)),swp)}
const opening=t=>{const a=1-pr(t,0,.35);if(a>0){x.save();x.globalAlpha=a;x.fillStyle=BG;x.fillRect(0,0,W,H);x.restore()}};
// Moving from one picture to the next. draw() the old one first, then call one of these with the new one; p runs 0..1.
function band(e,w,col){const s=150;x.fillStyle=col;x.beginPath();x.moveTo(e+s,0);x.lineTo(e+s+w,0);x.lineTo(e-s+w,H);x.lineTo(e-s,H);x.fill()}
function wipe(p,next){if(p<=0)return;if(p>=1)return next();const e=lerp(-420,W+170,io(p));x.save();x.beginPath();x.moveTo(-1,0);x.lineTo(e+150,0);x.lineTo(e-150,H);x.lineTo(-1,H);x.clip();next();x.restore();band(e-4,120,RED);band(e+112,26,GOLD);band(e+150,90,BG);band(e+236,10,GOLD)}
function iris(p,X,Y,next){if(p<=0)return;if(p>=1)return next();const r=Math.pow(p,2.2)*Math.hypot(Math.max(X,W-X),Math.max(Y,H-Y))+6;x.save();x.beginPath();x.arc(X,Y,r,0,7);x.clip();next();x.restore();x.lineWidth=16;x.strokeStyle=RED;x.beginPath();x.arc(X,Y,r,0,7);x.stroke();x.lineWidth=6;x.strokeStyle=GOLD;x.beginPath();x.arc(X,Y,r+14,0,7);x.stroke()}
function push(p,old,next){const q=io(cl(p));x.save();x.translate(0,-H*q);if(q<1)old();x.restore();x.save();x.translate(0,H*(1-q));if(q>0)next();x.restore();if(q>0&&q<1){x.fillStyle=RED;x.fillRect(0,H*(1-q)-14,W,14);x.fillStyle=GOLD;x.fillRect(0,H*(1-q)-20,W,6)}}
// every screen ends on the wolf, which is also how the next one opens, so the change between videos reads as one move
function wolf(t){x.fillStyle=BG;x.fillRect(0,0,W,H);const w=470,h=w*shield.height/shield.width,Y=500-h/2-40;glow(W/2,Y+h/2,620,'rgba(210,58,72,.55)',1);art(shield,(W-w)/2,Y,w,1,t);art(word,(W-900)/2,842,900,1,t)}
function ending(t,D){const s=D-2.6;if(t<s)return;wipe(pr(t,s,s+1),()=>wolf(pr(t,s+.9,s+2)));const a=pr(t,D-.35,D-.05);if(a>0){x.save();x.globalAlpha=a;x.fillStyle='#000';x.fillRect(0,0,W,H);x.restore()}}
