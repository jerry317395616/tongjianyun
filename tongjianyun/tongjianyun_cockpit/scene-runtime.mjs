// Build with three 0.170.0 and esbuild 0.25.12, from the repository root.
// esbuild tongjianyun/tongjianyun_cockpit/scene-runtime.mjs --bundle --minify --format=iife --global-name=Tjy3D --outfile=tongjianyun/public/js/cockpit-three.min.js
// Strip trailing whitespace in the bundled shader sources before committing.
export {WebGLRenderer,Scene,Group,OrthographicCamera,BoxGeometry,MeshStandardMaterial,Mesh,CylinderGeometry,SphereGeometry,Vector3,HemisphereLight,DirectionalLight,Box3,GridHelper} from "three";
export {OrbitControls} from "three/examples/jsm/controls/OrbitControls.js";
export {GLTFLoader} from "three/examples/jsm/loaders/GLTFLoader.js";
