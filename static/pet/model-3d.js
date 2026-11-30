import * as THREE from './three/three.module.min.js';
import { GLTFLoader } from './three/GLTFLoader.js';

// Load a real glTF mesh. The generated v1 mesh currently has no skeleton;
// interactions animate its whole body, not independently rigged limbs.
export async function createMili3D(container, {preview = false} = {}) {
  const renderer = new THREE.WebGLRenderer({alpha:true, antialias:true, powerPreference:'low-power'});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setClearColor(0x000000, 0);
  renderer.domElement.style.cssText = 'width:100%;height:100%;display:block';
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, .01, 100);
  camera.position.set(0, 0, 4.6);
  scene.add(new THREE.HemisphereLight(0xffffff, 0xe3c5a3, 1.1));
  const key = new THREE.DirectionalLight(0xffffff, 1.1); key.position.set(-3,4,5); scene.add(key);
  const fill = new THREE.DirectionalLight(0xffe5b7,.45); fill.position.set(3,1,3); scene.add(fill);
  let gltf;
  try { gltf = await new GLTFLoader().loadAsync('/static/pet/mili-generated-v1.glb'); }
  catch (err) { renderer.dispose(); throw err; }
  const object = gltf.scene;
  // The generated mesh has no separate hand or skeleton; deforming its hand
  // also tears its face, so keep its existing gentle full-body motion.
  const motion = { breath: {value:0}, lean: {value:0} };
  object.traverse(part => {
    if (part.isMesh && part.material && !Array.isArray(part.material)) {
      part.material.normalMap = null;
      part.material.onBeforeCompile = shader => {
        shader.uniforms.miliBreath = motion.breath;
        shader.uniforms.miliLean = motion.lean;
        shader.vertexShader = shader.vertexShader.replace('#include <common>',
          '#include <common>\nuniform float miliBreath;\nuniform float miliLean;');
        shader.vertexShader = shader.vertexShader.replace('#include <begin_vertex>',
          `#include <begin_vertex>
          float upper = smoothstep(-0.20, 0.40, position.y);
          float middle = smoothstep(-0.40, -0.12, position.y) * (1.0 - smoothstep(0.12, 0.48, position.y));
          transformed.x += miliLean * upper;
          transformed.xz *= 1.0 + miliBreath * middle;`);
      };
      part.material.needsUpdate = true;
    }
  });
  const bounds = new THREE.Box3().setFromObject(object), center = bounds.getCenter(new THREE.Vector3());
  const size = bounds.getSize(new THREE.Vector3()), extent=Math.max(size.x,size.y,size.z) || 1;
  object.position.sub(center); const parent=new THREE.Group(); parent.add(object);
  const baseScale = 1.85 / extent; parent.scale.setScalar(baseScale); scene.add(parent);
  container.appendChild(renderer.domElement);
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  let stopped=false, frame=0, start=performance.now(), reactAt=-10000, angle=Math.PI, targetAngle=Math.PI;
  let hovering = false, nextLook = 2.5, gaze = 0, gazeTarget = 0, previous = performance.now();
  function resize(){ const w=Math.max(1,container.clientWidth),h=Math.max(1,container.clientHeight); renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix(); }
  const ro = new ResizeObserver(resize); ro.observe(container); resize();
  parent.rotation.y = angle;
  renderer.render(scene, camera);
  const onPointerMove = event => { if(preview && event.buttons) targetAngle += event.movementX * .01; };
  if(preview) container.addEventListener('pointermove', onPointerMove);
  function draw(now){
    if(stopped)return;
    if(!document.hidden) {
      const t=(now-start)/1000, elapsed=(now-reactAt)/1000;
      const dt=Math.min(.05,Math.max(0,(now-previous)/1000));
      if (!reduced && !preview && t>nextLook) {
        gazeTarget=hovering ? 0 : (Math.random()-.5)*.14;
        nextLook=t+3.5+Math.random()*3;
      }
      gaze += ((hovering ? 0 : gazeTarget)-gaze)*(1-Math.exp(-dt*1.8));
      angle += (targetAngle-angle)*(1-Math.exp(-dt*7));
      // Anticipation, one jump, then a short soft landing.
      let jump=0, stretch=0;
      if (!reduced && elapsed>=0 && elapsed<1.0) {
        if (elapsed<.16) stretch=-.035*Math.sin(Math.PI*elapsed/.16);
        else if (elapsed<.7) {
          const phase=(elapsed-.16)/.54;
          jump=.12*Math.sin(Math.PI*phase);
          stretch=.025*Math.sin(Math.PI*phase);
        } else stretch=-.025*Math.sin(Math.PI*(elapsed-.7)/.3)*Math.exp(-(elapsed-.7)*5);
      }
      parent.rotation.y=angle + (reduced ? 0 : gaze);
      parent.rotation.z=0;
      parent.position.y=jump;
      motion.breath.value=reduced ? 0 : Math.sin(t*1.65)*.014;
      motion.lean.value=reduced ? 0 : Math.sin(t*.7)*.003 + (hovering ? .003 : 0);
      parent.scale.set(baseScale*(1-stretch*.55),baseScale*(1+stretch),baseScale*(1-stretch*.55));
      renderer.render(scene,camera);
    }
    previous=now;
    frame=requestAnimationFrame(draw);
  }
  frame=requestAnimationFrame(draw);
  return {
    react(){reactAt=performance.now(); gazeTarget=0;},
    hover(value){hovering=Boolean(value);},
    rotate(degrees){targetAngle+=degrees*Math.PI/180;},
    dispose(){stopped=true;cancelAnimationFrame(frame);ro.disconnect();container.removeEventListener('pointermove',onPointerMove);renderer.dispose();renderer.domElement.remove();}
  };
}
