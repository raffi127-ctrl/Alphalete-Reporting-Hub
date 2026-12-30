// "This week's promotions": the big ones get a moment each, Level 1 comes in six at a time.
const rows=G.promotions,heroes=rows.filter(r=>r.big),one=rows.filter(r=>!r.big),pages=[];for(let i=0;i<one.length;i+=6)pages.push(one.slice(i,i+6));
const MOVE=[2.6,3.8],HERO=3.6,PAGE=6.4,S0=4.0,S1=S0+heroes.length*HERO,DUR=S1+pages.length*PAGE+.6;
const LX=690;
function fit(s,max,size){x.font=serif(size);const w=x.measureText(s).width;return w>max?Math.floor(size*max/w):size}
function fitS(s,max,size){x.font=sans(size);const w=x.measureText(s).width;return sans(w>max?Math.floor(size*max/w):size)}
const at=r=>r.office;
function sparks(t,a){for(let i=0;i<90;i++){const sp=38+rnd(i)*80,y=H+40-((t*sp+rnd(i+200)*1300)%1300),X=rnd(i+400)*W+Math.sin(t*(.5+rnd(i+90))+i)*34,s=1.6+rnd(i+600)*3.8,f=a*(X>640&&t>S0?.5:1)*(.25+.6*Math.abs(Math.sin(t*(1+rnd(i+700)*1.6)+i)));x.save();x.globalAlpha=f*cl(y/420);x.fillStyle=i%6?GOLD:RED;x.translate(X,y);x.rotate(t*(.6+rnd(i))+i);x.fillRect(-s,-s,2*s,2*s);x.restore()}}
function burst(t,X,Y,seed){if(t<0||t>1.7)return;for(let i=0;i<70;i++){const an=rnd(i+seed)*6.283,sp=260+rnd(i+seed+50)*760,d=sp*(1-Math.exp(-2.2*t))/2.2,s=(3+rnd(i+seed+90)*6)*(1-t/1.7);x.save();x.globalAlpha=1-t/1.7;x.fillStyle=i%3?GOLD:RED;x.translate(X+Math.cos(an)*d,Y+Math.sin(an)*d*.7+150*t*t);x.rotate(an+t*6);x.fillRect(-s,-s*.6,2*s,1.2*s);x.restore()}}
function sweepText(s,X,Y,font,p,al='left'){txt(s,X,Y,font,INK,al);if(p<=0||p>=1)return;x.save();x.font=font;x.textAlign=al;const w=x.measureText(s).width,x0=al==='left'?X:X-w/2,c=x0+w*lerp(-.2,1.2,p),g=x.createLinearGradient(c-150,0,c+150,0);g.addColorStop(0,'rgba(240,201,113,0)');g.addColorStop(.5,GOLD);g.addColorStop(1,'rgba(240,201,113,0)');x.fillStyle=g;x.fillText(s,X,Y);x.restore()}
function hero(r,u,i){const a=Math.min(pr(u,0,.3),1-pr(u,HERO-.35,HERO)),s=lerp(60,0,out(pr(u,0,.7)))-lerp(0,50,io(pr(u,HERO-.35,HERO)));x.save();x.globalAlpha=a;burst(u-.15,LX+520,500,i*300);
 txt(r.title,LX+s,392,sans(50,600),GOLD);x.fillStyle=RED;x.fillRect(LX,420,out(pr(u,.2,.9))*330,8);sweepText(r.name,LX+s*1.6,576,serif(fit(r.name,1130,150)),pr(u,.8,2));txt(at(r),LX+s*2,668,fitS(at(r),1130,44),INK,'left',pr(u,.35,.8));if(r.trainer)txt(`Trained by ${r.trainer}`,LX+s*2.3,730,sans(38,400),SOFT,'left',pr(u,.5,.95));x.restore()}
function grid(P,u,last){const a=Math.min(pr(u,0,.3),last?1:1-pr(u,PAGE-.35,PAGE));x.save();x.globalAlpha=a;txt(P[0].title,LX,196,sans(50,600),GOLD);x.fillStyle=RED;x.fillRect(LX,224,out(pr(u,.1,.8))*330,8);
 const n=P.length,col=n>3?2:1,rh=n>4?246:n>3?290:250,cw=595;P.forEach((r,i)=>{const c=i%col,q=Math.floor(i/col),v=u-.3-i*.28,e=out(pr(v,0,.6)),X=LX+c*cw+lerp(80,0,e),Y=356+q*rh;if(v<=0)return;x.save();x.globalAlpha*=pr(v,0,.35);const f=fit(r.name,col>1?535:1100,col>1?68:92);sweepText(r.name,X,Y,serif(f),pr(v,.5,1.5));txt(at(r),X,Y+52,fitS(at(r),col>1?555:1130,33),INK);if(r.trainer)txt(`Trained by ${r.trainer}`,X,Y+96,sans(31,400),SOFT);x.restore()})
 x.restore()}
function draw(t){x.globalAlpha=1;x.fillStyle=BG;x.fillRect(0,0,W,H);glow(1300,560,950,'rgba(160,36,50,.42)',pr(t,2.8,4.2)*(.85+.15*Math.sin(t*1.3)));
 const wm=pr(t,3.2,4.6);if(wm>0){const w=880*(1+.05*Math.sin(t*.35));art(shield,1370-w/2,540-w*.57,w,.075*wm)}
 sparks(t,pr(t,1,3));const ta=pr(t,3.7,4.3);txt('This week\u2019s',88,684,serif(84),INK,'left',ta);txt('promotions',88,772,serif(84),INK,'left',ta);x.fillStyle=RED;x.fillRect(88,808,out(pr(t,4,4.9))*150,8);
 txt(`${rows.length} promotion${rows.length>1?'s':''}`,88,884,sans(40),SOFT,'left',pr(t,4.2,4.8));
 if(t>=S0&&t<S1){const i=Math.floor((t-S0)/HERO);hero(heroes[i],t-S0-i*HERO,i)}else if(t>=S1&&pages.length){const i=Math.min(pages.length-1,Math.floor((t-S1)/PAGE));grid(pages[i],t-S1-i*PAGE,i===pages.length-1)}
 logo(t,104,70,330,...MOVE);credit(t,G.song);fade(t,DUR)}
