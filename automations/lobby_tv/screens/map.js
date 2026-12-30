const DUR=28,MOVE=[2.6,3.8],T0=4.0,STEP=.3,FLY=.9;
const HQ=G.city['Plano'],by={};G.offices.forEach(([o,c,s])=>{(by[c]=by[c]||{c,s,n:0,p:G.city[c]}).n++});
const near=['Plano','Dallas','Grand Prairie','Fort Worth','McKinney'],C=Object.values(by),dist=c=>Math.hypot(c.p[0]-HQ[0],c.p[1]-HQ[1]);
C.sort((a,b)=>dist(a)-dist(b));let k=0;C.forEach(c=>{c.near=near.includes(c.c);c.go=c.near?T0-.5:T0+.2+STEP*(k++);c.at=c.near?T0+.1+near.indexOf(c.c)*.12:c.go+FLY});
const DONE=Math.max(...C.map(c=>c.at)),STATE={TX:'Texas',FL:'Florida'};
const L={Sacramento:[20,9,'left'],Denver:[20,9,'left'],Indianapolis:[-20,9,'right'],Memphis:[20,9,'left'],Southfield:[-20,-5,'right'],Odessa:[-2,39,'right'],Hartford:[0,-28,'center','Hartford, New Britain'],Orange:[20,9,'left'],Lubbock:[-20,9,'right'],'El Paso':[-20,9,'right'],Tyler:[20,13,'left'],Waco:[-20,9,'right'],Austin:[-20,6,'right'],'San Antonio':[-20,16,'right'],Houston:[20,14,'left'],'Corpus Christi':[20,17,'left'],Tampa:[-20,4,'right'],'Fort Myers':[-20,12,'right'],Orlando:[20,3,'left','Orlando, Maitland'],'Deerfield Beach':[20,-1,'left'],Miami:[22,21,'left']};
const Z={TX:{Plano:[18,-40,'left','Plano, Our HQ'],McKinney:[-24,-18,'right'],Odessa:[-28,14,'right'],Dallas:[34,14,'left'],'Grand Prairie':[4,54,'right'],'Fort Worth':[-26,12,'right'],Tyler:[28,14,'left'],Waco:[28,14,'left'],Austin:[28,14,'left'],'San Antonio':[-28,16,'right'],Houston:[28,16,'left'],'Corpus Christi':[28,16,'left'],Lubbock:[-28,14,'right'],'El Paso':[28,-14,'left']},FL:{Tampa:[-28,8,'right'],'Fort Myers':[-28,14,'right'],Orlando:[28,8,'left','Orlando and Maitland'],'Deerfield Beach':[28,2,'left'],Miami:[28,24,'left']}};
const V={us:{c:[1215,560],f:[1215,560],z:1},TX:{c:G.view.TX,f:[1235,560],z:2.75},FL:{c:G.view.FL,f:[1250,540],z:4}};
const T=[12.8,14.4,17.7,19.4,22.4,24];
function cam(t){const m=(a,b,p)=>{p=io(p);const z=Math.exp(lerp(Math.log(a.z),Math.log(b.z),p)),q=a.z===b.z?p:(1/a.z-1/z)/(1/a.z-1/b.z);return{z,c:[0,1].map(i=>lerp(a.c[i],b.c[i],q)),f:[0,1].map(i=>lerp(a.f[i],b.f[i],q))}};
 if(t<T[0])return V.us;if(t<T[1])return m(V.us,V.TX,pr(t,T[0],T[1]));if(t<T[2])return V.TX;if(t<T[3])return m(V.TX,V.FL,pr(t,T[2],T[3]));if(t<T[4])return V.FL;if(t<T[5])return m(V.FL,V.us,pr(t,T[4],T[5]));return V.us}
const seen=(t,a,b)=>Math.min(pr(t,a,a+.5),1-pr(t,b-.45,b));
function side(t){// numbers under the logo
 const n=C.filter(c=>t>=c.at),us=Math.max(seen(t,T0-.4,T[0]+.35),t>T[4]?pr(t,T[5]-.4,T[5]+.1):0),set=(h,rows,a)=>{if(a<=0)return;const X=88;txt(h,X,592,serif(70),INK,'left',a);x.save();x.globalAlpha*=a;x.fillStyle=RED;x.fillRect(X,622,150*a,7);x.restore();rows.forEach(([v,w],i)=>{txt(String(v),X-3,752+i*112,serif(104),GOLD,'left',a);txt(v===1?w.replace(/ies$/,'y').replace(/s$/,''):w,X+146,752+i*112,sans(38),SOFT,'left',a)})};
 set('Where we are',[[n.reduce((s,c)=>s+c.n,0),'offices'],[n.length,'cities'],[new Set(n.map(c=>c.s)).size,'states']],us);
 for(const [s,a,b] of [['TX',T[0]+.7,T[2]+.3],['FL',T[2]+.8,T[4]+.3]]){const q=C.filter(c=>c.s===s);set(STATE[s],[[q.reduce((v,c)=>v+c.n,0),'offices'],[q.length,'cities']],seen(t,a,b))}}
function draw(t){x.globalAlpha=1;x.fillStyle=BG;x.fillRect(0,0,W,H);const v=cam(t),P=p=>[(p[0]-v.c[0])*v.z+v.f[0],(p[1]-v.c[1])*v.z+v.f[1]],[hx,hy]=P(HQ);
 glow(1250,620,900,'rgba(150,34,46,.32)',pr(t,2.8,4.5));
 // the map spreads out from the home office
 const wave=(t-3)*620,on=C.filter(c=>t>c.at),r=4*Math.pow(v.z,.82)*.86;
 if(t>3)for(const d of G.dots){const D=Math.hypot(d[0]-HQ[0],d[1]-HQ[1]);if(D>wave)continue;const [X,Y]=P(d);if(X<440||X>W+9||Y<-9||Y>H+9)continue;const e=wave-D,edge=e<150?1-e/150:0;let lit=0;for(const c of on){const q=Math.hypot(d[0]-c.p[0],d[1]-c.p[1]);if(q<62)lit=Math.max(lit,(1-q/62)*out(pr(t,c.at,c.at+.7)))}
  const base=d[2]?[112,94,58]:[58,54,46],w=.5+.5*Math.sin(t*1.5-D/75),m=cl(lit*.85+w*.1),col=base.map((b,i)=>Math.round(lerp(lerp(b,[240,201,113][i],m),[226,66,80][i],edge)));
  x.fillStyle=`rgb(${col})`;x.beginPath();x.arc(X,Y,r*(1+edge*.7+lit*.25),0,7);x.fill()}
 // lines out of the home office
 x.lineCap='round';for(const c of C){if(c.near)continue;const p=pr(t,c.go,c.at);if(p<=0)continue;const [X,Y]=P(c.p),d=Math.hypot(X-hx,Y-hy),mx=(X+hx)/2,my=(Y+hy)/2-d*.26,Q=u=>[(1-u)**2*hx+2*u*(1-u)*mx+u*u*X,(1-u)**2*hy+2*u*(1-u)*my+u*u*Y],seg=(a,b,col,w,al)=>{x.save();x.globalAlpha=al;x.strokeStyle=col;x.lineWidth=w;x.beginPath();for(let i=0;i<=28;i++){const z=Q(lerp(a,b,i/28));i?x.lineTo(...z):x.moveTo(...z)}x.stroke();x.restore()},e=io(p);
  seg(0,e,DEEP,2.6,p<1?.9:lerp(.9,.42,pr(t,c.at,c.at+1)));if(p<1){seg(Math.max(0,e-.22),e,RED,5,1);const z=Q(e);glow(z[0],z[1],34,'rgba(255,214,130,.9)',1)}
  else{const u=((t-c.at)/3.4+c.p[0]*.013)%1;if(t>c.at+.8){seg(Math.max(0,u-.09),u,'#ffe6ae',3.6,.9*Math.sin(Math.PI*u))}}}
 // offices
 for(const c of C){if(t<c.at)continue;const [X,Y]=P(c.p),b=back(pr(t,c.at,c.at+.45)),R=(c.c==='Plano'?12:9)*Math.pow(v.z,.28)*b,q=pr(t,c.at,c.at+.9);if(q<1){x.strokeStyle=RED;x.globalAlpha=1-q;x.lineWidth=5;x.beginPath();x.arc(X,Y,14+56*out(q),0,7);x.stroke();x.globalAlpha=1}
  glow(X,Y,R*3.4,'rgba(240,201,113,.6)',.55+.3*Math.sin(t*2.4+X));x.fillStyle=c.c==='Plano'?RED:GOLD;x.strokeStyle=c.c==='Plano'?'#ffe6ae':BG;x.lineWidth=3;x.beginPath();x.arc(X,Y,Math.max(0,R),0,7);x.fill();x.stroke()}
 if(t>T0){const q=(t*.6)%1;x.globalAlpha=(1-q)*.8;x.strokeStyle=RED;x.lineWidth=4;x.beginPath();x.arc(hx,hy,16+q*64,0,7);x.stroke();x.globalAlpha=1}
 // names
 const full=1-pr(v.z,1.02,1.35);if(full>0){for(const c of C){const l=L[c.c];if(!l)continue;const [X,Y]=P(c.p);txt(l[3]||c.c,X+l[0],Y+l[1],sans(29),INK,l[2],full*pr(t,c.at+.1,c.at+.5),8)}
  const a=full*pr(t,T0+.3,T0+.8);x.save();x.globalAlpha=a;x.strokeStyle=GOLD;x.lineWidth=3;x.beginPath();x.moveTo(hx-6,hy-34);x.lineTo(hx-6,hy-112);x.stroke();x.restore();txt('Dallas\u2013Fort Worth',hx-6,hy-164,sans(37,600),GOLD,'center',a,9);txt('Plano, Dallas, Fort Worth, Grand Prairie, McKinney',hx-6,hy-126,sans(29),INK,'center',a,8)}
 for(const [s,a,b] of [['TX',T[1]-.5,T[2]+.35],['FL',T[3]-.5,T[4]+.35]]){let i=0;for(const c in Z[s]){const l=Z[s][c],[X,Y]=P(G.city[c]);txt(l[3]||c,X+l[0],Y+l[1],sans(38),c==='Plano'?GOLD:INK,l[2],seen(t,a+.05*i++,b),10)}}
 // keeps the map off the logo and numbers
 const g=x.createLinearGradient(450,0,600,0);g.addColorStop(0,BG);g.addColorStop(1,'rgba(14,13,11,0)');if(t>3){x.fillStyle=g;x.fillRect(0,0,600,H)}
 side(t);logo(t,104,70,262,...MOVE);credit(t,G.song);fade(t,DUR)}
