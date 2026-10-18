"""
3D scene for the browser. The meshes are sent once as one binary blob; afterwards every
telemetry frame carries only a position + quaternion per visual mesh.

Poses come from a kinematic "mirror" of the official model: feed it joint angles (from the
simulator or from the real robot) and it computes where every part is. So the browser view
works the same for every backend.
"""
from __future__ import annotations

import hashlib
import json
import threading

import mujoco
import numpy as np

from r1.joints import JOINT_SPECS, SIM_JOINTS, JointId
from simulator.mujoco_robot import SCENE_XML, STAND_HEIGHT

# The CAD meshes have ~450k triangles: far more than a preview needs, and slow on phones.
# Each part is simplified to this share of its triangles (small parts are kept as they are).
KEEP_SHARE = 0.15
KEEP_MIN_FACES = 400


def simplify(verts: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if len(faces) <= KEEP_MIN_FACES:
        return verts, faces
    try:
        import fast_simplification
    except ImportError:          # optional: without it the browser just gets the full meshes
        return verts, faces
    target = max(KEEP_MIN_FACES, int(len(faces) * KEEP_SHARE))
    v, f = fast_simplification.simplify(verts, faces, target_reduction=1 - target / len(faces))
    return v.astype(np.float32), f.astype(np.uint32)


class Scene:
    def __init__(self) -> None:
        m = self.model = mujoco.MjModel.from_xml_path(str(SCENE_XML))
        self.data = mujoco.MjData(m)
        self._lock = threading.Lock()
        self._qadr = {jid: m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, JOINT_SPECS[jid].mjcf_name)]
                      for jid in SIM_JOINTS}
        # Visual meshes only (collision geoms collide but aren't drawn)
        self.geoms = [g for g in range(m.ngeom)
                      if m.geom_type[g] == mujoco.mjtGeom.mjGEOM_MESH and m.geom_contype[g] == 0
                      and m.geom_conaffinity[g] == 0]
        self.mesh_ids = sorted({int(m.geom_dataid[g]) for g in self.geoms})
        self._blob, self._meta = self._export()

    def _export(self) -> tuple[bytes, dict]:
        m = self.model
        verts, faces, meshes = [], [], []
        v_off = f_off = 0
        for mid in self.mesh_ids:
            va, vn = m.mesh_vertadr[mid], m.mesh_vertnum[mid]
            fa, fn = m.mesh_faceadr[mid], m.mesh_facenum[mid]
            v, f = simplify(m.mesh_vert[va:va + vn].astype(np.float32),
                            m.mesh_face[fa:fa + fn].astype(np.uint32))   # indices are local to the mesh
            vn, fn = len(v), len(f)
            verts.append(v)
            faces.append(f)
            meshes.append({"name": mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_MESH, mid),
                           "vert_offset": v_off, "vert_count": int(vn),
                           "face_offset": f_off, "face_count": int(fn)})
            v_off += int(vn)
            f_off += int(fn)
        vert_bytes = np.concatenate(verts).tobytes()
        meta = {
            "meshes": meshes,
            "geoms": [{"mesh": self.mesh_ids.index(int(m.geom_dataid[g])),
                       "rgba": [round(float(c), 3) for c in m.geom_rgba[g]]} for g in self.geoms],
            "vert_bytes": len(vert_bytes),     # blob = all float32 xyz vertices, then all uint32 faces
            "up": [0, 0, 1],
        }
        blob = vert_bytes + np.concatenate(faces).tobytes()
        meta["version"] = hashlib.sha1(blob).hexdigest()[:12]   # the page asks for meshes.bin?v=this
        return blob, meta

    def meta_json(self) -> str:
        return json.dumps(self._meta)

    def mesh_blob(self) -> bytes:
        return self._blob

    def poses(self, positions: dict[JointId, float], base_pose: tuple[float, ...] | None) -> list[float]:
        """Flat [x, y, z, qw, qx, qy, qz] for each visual geom, in self.geoms order."""
        with self._lock:
            d = self.data
            d.qpos[0:7] = base_pose if base_pose is not None else (0, 0, STAND_HEIGHT, 1, 0, 0, 0)
            for jid, adr in self._qadr.items():
                d.qpos[adr] = positions.get(jid, 0.0)
            mujoco.mj_kinematics(self.model, d)
            out, quat = [], np.zeros(4)
            for g in self.geoms:
                mujoco.mju_mat2Quat(quat, d.geom_xmat[g])
                out.extend(d.geom_xpos[g].tolist())
                out.extend(quat.tolist())
            return [round(v, 4) for v in out]
