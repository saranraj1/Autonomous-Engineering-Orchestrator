import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { TaskGraphPayload, TaskNodeData } from '../types';

interface Topology3DCanvasProps {
  graph: TaskGraphPayload;
  selectedTaskId: string | null;
  onSelectTask: (task: TaskNodeData) => void;
}

function colorForTaskStatus(status: string): number {
  const s = (status || '').toUpperCase();
  if (s.includes('COMPLETE') || s.includes('INTEGRATED') || s.includes('VERIF') || s === 'APPROVED' || s === 'READY_FOR_INTEGRATION') {
    return 0x22c55e;
  }
  if (s === 'RUNNING' || s === 'EXECUTING') return 0x38bdf8;
  if (s.includes('FAIL') || s.includes('REJECT') || s.includes('BLOCKED') || s.includes('CONFLICT')) return 0xef4444;
  if (s === 'PENDING' || s === 'READY' || s === 'DRAFT') return 0xf59e0b;
  return 0x8a909e;
}

export function Topology3DCanvas({ graph, selectedTaskId, onSelectTask }: Topology3DCanvasProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const onSelectRef = useRef(onSelectTask);
  onSelectRef.current = onSelectTask;

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

    const width = container.clientWidth || 720;
    const height = container.clientHeight || 420;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x060709);

    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 200);
    camera.position.set(0, 7.5, 16.5);

    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    container.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = !reducedMotion;
    controls.dampingFactor = 0.06;
    controls.minDistance = 6;
    controls.maxDistance = 42;
    controls.target.set(0, 0.5, 0);

    // Subtle monochrome coordinate grid
    const grid = new THREE.GridHelper(28, 28, 0x252936, 0x12141c);
    grid.position.y = -2.2;
    scene.add(grid);

    const ambient = new THREE.AmbientLight(0xffffff, 0.75);
    scene.add(ambient);
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.15);
    keyLight.position.set(10, 14, 12);
    scene.add(keyLight);

    // Group tasks by topological tier for deterministic X/Y/Z layout
    const byTier = new Map<number, TaskNodeData[]>();
    for (const t of graph.tasks) {
      const list = byTier.get(t.tier) || [];
      list.push(t);
      byTier.set(t.tier, list);
    }
    const maxTier = Math.max(1, ...graph.tasks.map((t) => t.tier || 1));
    const midTier = (maxTier + 1) / 2;

    const posMap = new Map<string, THREE.Vector3>();
    const pickables: THREE.Mesh[] = [];
    const disposables: Array<{ dispose: () => void }> = [];

    const boxGeo = new THREE.BoxGeometry(2.1, 0.9, 1.35);
    const edgeBoxGeo = new THREE.EdgesGeometry(boxGeo);
    disposables.push(boxGeo, edgeBoxGeo);

    for (const [tier, tasks] of byTier.entries()) {
      tasks.forEach((task, idx) => {
        const yOffset = (tasks.length - 1) * 1.4 - idx * 2.8;
        const prio = (task.priority || '').toUpperCase();
        const riskZ = prio === 'CRITICAL' ? 1.8 : prio === 'HIGH' ? 1.0 : 0.0;
        const discZ = (task.discovery_depth || 0) * 1.25;
        const x = (tier - midTier) * 5.0;
        const y = yOffset * 0.65 + 0.5;
        const z = riskZ + discZ;
        const pos = new THREE.Vector3(x, y, z);
        posMap.set(task.id, pos);

        const isSelected = task.id === selectedTaskId;
        const statusColor = colorForTaskStatus(task.status);

        const mat = new THREE.MeshStandardMaterial({
          color: isSelected ? 0x1f2430 : 0x0e1016,
          roughness: 0.45,
          metalness: 0.25,
          emissive: new THREE.Color(statusColor),
          emissiveIntensity: isSelected ? 0.35 : 0.14,
        });
        disposables.push(mat);

        const mesh = new THREE.Mesh(boxGeo, mat);
        mesh.position.copy(pos);
        mesh.userData = { task };
        scene.add(mesh);
        pickables.push(mesh);

        const wireMat = new THREE.LineBasicMaterial({
          color: isSelected ? 0xf4f4f5 : statusColor,
          transparent: true,
          opacity: isSelected ? 0.95 : 0.72,
        });
        disposables.push(wireMat);
        const wire = new THREE.LineSegments(edgeBoxGeo, wireMat);
        mesh.add(wire);
      });
    }

    // Dependency connectors
    const lineMatDefault = new THREE.LineBasicMaterial({ color: 0x3b4152, transparent: true, opacity: 0.85 });
    const lineMatHighlight = new THREE.LineBasicMaterial({ color: 0xe4e4e7, transparent: true, opacity: 0.95 });
    disposables.push(lineMatDefault, lineMatHighlight);

    for (const e of graph.edges) {
      const pA = posMap.get(e.source);
      const pB = posMap.get(e.target);
      if (!pA || !pB) continue;
      const start = pA.clone().add(new THREE.Vector3(1.05, 0, 0));
      const end = pB.clone().add(new THREE.Vector3(-1.05, 0, 0));
      const mid = start.clone().lerp(end, 0.5);
      mid.z += 0.25;
      const curve = new THREE.QuadraticBezierCurve3(start, mid, end);
      const pts = curve.getPoints(16);
      const lineGeo = new THREE.BufferGeometry().setFromPoints(pts);
      disposables.push(lineGeo);
      const isLit = selectedTaskId && (e.source === selectedTaskId || e.target === selectedTaskId);
      const line = new THREE.Line(lineGeo, isLit ? lineMatHighlight : lineMatDefault);
      scene.add(line);
    }

    // Raycast click to select node
    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    let downX = 0;
    let downY = 0;

    const onPointerDown = (ev: PointerEvent) => {
      downX = ev.clientX;
      downY = ev.clientY;
    };

    const onPointerUp = (ev: PointerEvent) => {
      if (Math.hypot(ev.clientX - downX, ev.clientY - downY) > 6) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(pickables, false);
      if (hits.length > 0) {
        const t = hits[0].object.userData?.task as TaskNodeData | undefined;
        if (t) onSelectRef.current(t);
      }
    };

    renderer.domElement.addEventListener('pointerdown', onPointerDown);
    renderer.domElement.addEventListener('pointerup', onPointerUp);

    const resizeObserver = new ResizeObserver(() => {
      const w = container.clientWidth;
      const h = container.clientHeight;
      if (w <= 0 || h <= 0) return;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObserver.observe(container);

    let rafId = 0;
    const renderFrame = () => {
      controls.update();
      renderer.render(scene, camera);
      rafId = requestAnimationFrame(renderFrame);
    };
    renderFrame();

    return () => {
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onPointerDown);
      renderer.domElement.removeEventListener('pointerup', onPointerUp);
      controls.dispose();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [graph, selectedTaskId]);

  return (
    <div className="relative w-full h-[430px] rounded-[5px] overflow-hidden border border-[#1d2028] bg-[#060709]">
      <div ref={mountRef} className="w-full h-full" />
      <div className="pointer-events-none absolute top-2.5 left-3 flex flex-wrap items-center gap-2 text-[11px] font-mono-data text-[#9aa0ae] bg-[#090a0d]/90 border border-[#1d2028] px-2.5 py-1 rounded">
        <span>X: Topological Tier</span>
        <span>•</span>
        <span>Y: Lane</span>
        <span>•</span>
        <span>Z: Risk / Discovery Depth</span>
      </div>
      <div className="pointer-events-none absolute bottom-2.5 left-3 text-[11px] text-[#8a909e] bg-[#090a0d]/90 border border-[#1d2028] px-2.5 py-1 rounded">
        Drag to orbit • Scroll to zoom • Click a node to inspect
      </div>
    </div>
  );
}
