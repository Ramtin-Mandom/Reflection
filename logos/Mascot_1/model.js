// Front-facing Elder. Vertex coordinates use the original 1254 x 1254 artwork.
// Two separate surfaces let the head turn without moving the base.
function createElderModel(canvas, img) {
'use strict';
const rim=[[25,578],[28,536],[36,485],[47,442],[62,397],[82,352],[102,315],[122,282],[142,253],[162,228],[182,205],[202,185],[222,166],[242,148],[262,132],[282,117],[302,103],[322,89],[342,77],[362,66],[382,58],[402,51],[422,47],[442,45],[462,45],[482,48],[502,54],[522,62],[542,72],[562,84],[582,97],[602,112],[642,141],[702,186],[762,229],[842,284],[922,340],[955,362],[965,373],[971,394],[975,442],[978,522],[979,606]];
const base=[[903,422],[965,382],[981,368],[1042,335],[1102,304],[1162,273],[1176,268],[1193,269],[1196,281]];
function rows(list,body,fn){
 for(let r=0;r<list.length-1;r++){
  const [a,w]=list[r],[b,v]=list[r+1];
  for(let i=0,n=Math.ceil((b-a)/12);i<n;i++){const y=a+(b-a)*i/n;fn(y,w+(v-w)*i/n,body?627:623+Math.max(0,y-600)*.009)}
 }
 fn(...list.at(-1),627)
}
// Model the head as rounded horizontal cross sections and a separate rooted neck.
function makeMesh(body){
 const vs=[],ix=[],cols=72;
 let start=0;
 rows(body?base:rim,body,(y,left,center)=>{
  for(let j=0;j<=cols;j++){
   const u=j*2/cols-1, x=center+(center-left)*u, dx=x-627;
   const dome=Math.sqrt(Math.max(.004,1-u*u)), cheek= Math.max(0,1-((y-467)/600)**2);
   const nose= Math.max(0,1-Math.max(0,Math.abs(dx)-34)/33)*Math.min(1,Math.max(0,(y-410)/80),Math.max(0,(770-y)/60));
   const z=body?95*dome:((200+155*cheek)*dome*Math.min(1,Math.sqrt((y-20)/323))+nose*65);
   vs.push(x,y,z);
   if(start&&j){const p=start+j;ix.push(p-cols-2,p-cols-1,p,p-cols-2,p,p-1)}
  }
  start+=cols+1
 });
 return [new Float32Array(vs),new Uint16Array(ix)]
}
function gpu(gl){
 const program=gl.createProgram();
 function shader(kind,s){const h=gl.createShader(kind);gl.shaderSource(h,s);gl.compileShader(h);if(!gl.getShaderParameter(h,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(h));gl.attachShader(program,h)}
 shader(gl.VERTEX_SHADER,`
 attribute vec3 a;uniform vec4 pose;uniform float body;
 varying vec2 point;
 void main(){
  point=a.xy;
  float x=a.x-627.,y=a.y-966.,z=a.z-115.;
  float yaw=pose.x,pitch=pose.y;
  float xx=x*cos(yaw)+z*sin(yaw);
  float zz=z*cos(yaw)-x*sin(yaw);
  float yy=y*cos(pitch)-zz*sin(pitch);
  float depth=zz*cos(pitch)+y*sin(pitch);
  float neck=clamp((1196.-a.y)/210.,0.,1.);
  if(body>.5){
   xx=x+neck*yaw*25.;
   yy=y-33.-max(0.,966.-a.y)*.35;
   yy=mix(y,yy,neck);
   point.y=max(985.,a.y);
   depth=-240.;
  }
  float offset=pose.z*(body>.5?neck:1.);
  gl_Position=vec4(xx/712.,(604.-yy-966.-offset)/712.,-depth/1800.,1.);
 }`);
 shader(gl.FRAGMENT_SHADER,`
 precision highp float;
 uniform sampler2D paint;
 uniform vec4 pose,react;
 uniform float body;
 varying vec2 point;
 float box(vec2 p,vec2 b){vec2 d=abs(p)-b;return length(max(d,vec2(0.)))+min(max(d.x,d.y),0.);}
 void main(){
   vec2 p=point;vec3 c=texture2D(paint,p/1254.).rgb;
   vec3 ice=vec3(.36,.80,1.);
   if(body<.5){
    float ex=abs(p.x-625.)-211.;
    vec2 e=vec2(ex,p.y-505.);
    float eye=1.-smoothstep(1.,6.,box(e,vec2(105.,8.)));
    float gaze=exp(-pow(abs((p.x-625.-sign(p.x-625.)*211.-pose.x*510.)/34.),2.));
    c=mix(c,vec3(.064,.1,.13),eye*(1.-pose.w));
    c+=ice*(.13+.3*react.y+gaze*.33)*pose.w*exp(-length(e*vec2(.12,.7))*.08);
    c+=vec3(.3,.07,.02)*eye*gaze*pose.w;
    float radius=length(p-vec2(626.,278.));
    c+=ice*(.07+react.y*.39+react.x*.13)*(1.-smoothstep(115.,160.,radius));
    float tile=clamp(floor((p.x-445.)/45.5),0.,7.);
    float wave=sin(tile*2.5+react.z*17.);
    float level=clamp(react.x*(.9+.35*wave),0.,1.);
    vec2 tooth=vec2(p.x-468.-45.5*tile,p.y-819.);
    float gap=react.x*16.;
    float panel=1.-smoothstep(-1.,1.,box(tooth,vec2(17.,23.)));
    if(panel>0. && gap>.1){
     float v=(abs(tooth.y)-gap)/max(1.,23.-gap);
     vec3 metal=texture2D(paint,vec2(p.x,819.+23.*sign(tooth.y)*max(0.,v))/1254.).rgb;
     vec3 light=mix(vec3(.035,.12,.19),vec3(.42,.88,1.),smoothstep(.0,.42,level)*(1.-smoothstep(.24,1.,-v)));
     c=mix(c,mix(light,metal,smoothstep(-.09,.09,v)),panel);
    }
    c+=ice*level*.39*exp(-length(tooth*vec2(.54,1.))*.026);
    c+=ice*.15*react.x*exp(-abs(p.x-626.)*.05)*smoothstep(435.,545.,p.y)*(1.-smoothstep(645.,717.,p.y));
    float spec=exp(-abs(p.x-400.-pose.x*1550.+(p.y-300.)*.5)*.008);
    c+=vec3(.12,.16,.18)*spec*min(abs(pose.x*9.),1.);
   }else{
    c*=mix(.22,1.,smoothstep(948.,1032.,p.y));
    c+=ice*react.x*.5*exp(-abs(p.x-627.)*.065);
   }
   gl_FragColor=vec4(c,1.);
 }`);
 gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);
 function mesh(body){
   const [v,i]=makeMesh(body);
   const vb=gl.createBuffer(),ib=gl.createBuffer();
   gl.bindBuffer(gl.ARRAY_BUFFER,vb);gl.bufferData(gl.ARRAY_BUFFER,v,gl.STATIC_DRAW);
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,i,gl.STATIC_DRAW);
   return {vb,ib,count:i.length,body}
 }
 const parts=[mesh(true),mesh(false)],slot=gl.getAttribLocation(program,'a');
 const loc=k=>gl.getUniformLocation(program,k),body=loc('body'),pose=loc('pose'),react=loc('react');
 gl.enableVertexAttribArray(slot);gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
 gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);
 for(const n of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,n,gl.CLAMP_TO_EDGE);
 gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
 return (x,y,b,l,v,h,t)=>{
   gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   gl.uniform4f(pose,x,y,b,l);gl.uniform4f(react,v,h,t,0);
   for(const m of parts){
    gl.uniform1f(body,+m.body);gl.bindBuffer(gl.ARRAY_BUFFER,m.vb);gl.vertexAttribPointer(slot,3,gl.FLOAT,false,0,0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.ib);gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_SHORT,0)
   }
 }
}
function basic(c){
 const cx=c.getContext('2d');
 function trace(list,body){
  const pts=[];rows(list,body,(y,x,m)=>pts.push([x,y,2*m-x]));
  cx.beginPath();for(const [x,y] of pts)cx.lineTo(x,y);
  for(const [,y,x] of pts.reverse())cx.lineTo(x,y);
  cx.closePath();cx.clip();cx.drawImage(img,0,0)
 }
 return (x,y,b,l,v,h,t)=>{
  cx.clearRect(0,0,c.width,c.height);cx.save();
  cx.scale(c.width/1424,c.height/1424);cx.translate(85,108);
  cx.save();trace(base,true);cx.restore();
  cx.translate(627+100*x,966+b-80*y);cx.rotate(.22*x);cx.translate(-627,-966);
  trace(rim,false);
  cx.fillStyle='#111c24';cx.globalAlpha=1-l;cx.fillRect(299,490,228,30);cx.fillRect(724,490,228,30);
  cx.fillStyle='#81e4ff';cx.globalAlpha=.38*h;cx.beginPath();cx.arc(626,278,133,0,7);cx.fill();
  cx.globalAlpha=Math.min(1,2*v);
  for(let j=0;j<8;j++){const a=v*(16+6*Math.sin(j*2.5+t*17));cx.fillRect(452+45.5*j,819-a,32,2*a)}
  cx.restore()
 }
}

 const gl=canvas.getContext('webgl',{alpha:true,antialias:true,preserveDrawingBuffer:false});
 return gl ? gpu(gl) : basic(canvas);
}
