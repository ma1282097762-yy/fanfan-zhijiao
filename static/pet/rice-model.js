/* Dependency-free WebGL prototype: a small, genuinely 3D rice mascot. */
export function createRiceModel(canvas) {
  const gl = canvas.getContext('webgl', { alpha:true, antialias:true, premultipliedAlpha:true });
  if (!gl) return null;
  const vertex = `attribute vec3 p; attribute vec3 n;
    uniform vec3 pos; uniform vec3 scale; uniform float angle; uniform float tilt; uniform float bob;
    varying vec3 normal;
    void main(){
      float c=cos(angle),s=sin(angle); vec3 v=p*scale; v.xy=mat2(c,s,-s,c)*v.xy; v+=pos;
      float a=cos(tilt),b=sin(tilt); v.xy=mat2(a,b,-b,a)*v.xy; v.y+=bob;
      normal=normalize(vec3(n.x/max(scale.x,.01),n.y/max(scale.y,.01),n.z/max(scale.z,.01)));
      gl_Position=vec4(v.x*.48,v.y*.48,-v.z*.18,1.0);
    }`;
  const fragment = `precision mediump float; uniform vec3 color; varying vec3 normal;
    void main(){ vec3 light=normalize(vec3(-.45,.8,1.3)); float d=max(dot(normalize(normal),light),0.0);
      gl_FragColor=vec4(color*(.62+.38*d),1.0); }`;
  function shader(type, source) {
    const value=gl.createShader(type); gl.shaderSource(value,source); gl.compileShader(value);
    if (!gl.getShaderParameter(value,gl.COMPILE_STATUS)) throw new Error('WebGL shader failed');
    return value;
  }
  const program=gl.createProgram();
  try { gl.attachShader(program,shader(gl.VERTEX_SHADER,vertex)); gl.attachShader(program,shader(gl.FRAGMENT_SHADER,fragment)); gl.linkProgram(program); }
  catch { return null; }
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  const vertices=[], normals=[], indices=[];
  const rows=24, cols=32;
  for(let i=0;i<=rows;i++){
    const lat=Math.PI*i/rows, y=Math.cos(lat), r=Math.sin(lat);
    for(let j=0;j<=cols;j++){
      const lon=2*Math.PI*j/cols, x=r*Math.cos(lon), z=r*Math.sin(lon);
      vertices.push(x,y,z); normals.push(x,y,z);
    }
  }
  for(let i=0;i<rows;i++) for(let j=0;j<cols;j++){
    const a=i*(cols+1)+j,b=a+cols+1; indices.push(a,b,a+1,b,b+1,a+1);
  }
  function buffer(name,data){ const b=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,b); gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data),gl.STATIC_DRAW); const loc=gl.getAttribLocation(program,name); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc,3,gl.FLOAT,false,0,0); }
  buffer('p',vertices); buffer('n',normals);
  const index=gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,index); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);
  const u=Object.fromEntries(['pos','scale','angle','tilt','bob','color'].map(k=>[k,gl.getUniformLocation(program,k)]));
  const white=[1,.96,.87], blush=[1,.58,.48], brown=[.30,.16,.10], gold=[1,.72,.23], deepGold=[.83,.48,.12], wood=[.63,.35,.13], mouth=[.62,.25,.19];
  const parts=[];
  const add=(pos,scale,color,angle=0)=>parts.push({pos,scale,color,angle});
  // The body, hands, feet, apron, pocket, face and spoon are separate 3D meshes.
  add([0,.02,0],[.81,1.04,.64],white);
  add([-.53,-.34,.44],[.23,.19,.17],white,.35); add([.58,-.15,.42],[.18,.30,.16],white,-.45);
  add([-.38,-.91,.16],[.23,.15,.22],white); add([.38,-.91,.16],[.23,.15,.22],white);
  add([0,-.48,.53],[.53,.32,.17],gold); add([0,-.50,.70],[.30,.16,.05],[1,.79,.32]);
  add([-.42,-.26,.65],[.06,.06,.05],[1,.83,.47]); add([.42,-.26,.65],[.06,.06,.05],[1,.83,.47]);
  add([-.24,.25,.60],[.21,.055,.035],brown,-.1); // wink
  add([.25,.27,.60],[.13,.18,.06],brown); add([.29,.34,.66],[.035,.05,.02],[1,1,1]);
  add([-.49,.03,.53],[.115,.07,.035],blush,-.2); add([.49,.03,.53],[.115,.07,.035],blush,.2);
  add([0,.01,.67],[.15,.13,.035],mouth); add([0,-.045,.70],[.095,.055,.025],[1,.54,.43]);
  add([.76,.52,.39],[.045,.51,.05],wood,-.28); add([.91,.98,.39],[.16,.22,.06],[.73,.45,.20],-.28);
  let running=true, frame=0, started=performance.now(), visible=true;
  const reduce=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  function draw(time){
    if(!running)return;
    if(visible){
      const ratio=Math.min(window.devicePixelRatio||1,2), size=Math.max(1,Math.round(canvas.clientWidth*ratio));
      if(canvas.width!==size||canvas.height!==size){canvas.width=size;canvas.height=size;}
      gl.viewport(0,0,canvas.width,canvas.height); gl.clearColor(0,0,0,0); gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
      const t=(time-started)/1000; gl.uniform1f(u.tilt,reduce?0:Math.sin(t*1.3)*.045); gl.uniform1f(u.bob,reduce?0:Math.sin(t*2)*.025);
      for(const part of parts){gl.uniform3fv(u.pos,part.pos);gl.uniform3fv(u.scale,part.scale);gl.uniform3fv(u.color,part.color);gl.uniform1f(u.angle,part.angle);gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);}
    }
    frame=requestAnimationFrame(draw);
  }
  frame=requestAnimationFrame(draw);
  const onVisibility=()=>{visible=!document.hidden;}; document.addEventListener('visibilitychange',onVisibility);
  return { dispose(){running=false;cancelAnimationFrame(frame);document.removeEventListener('visibilitychange',onVisibility);gl.deleteProgram(program);} };
}
