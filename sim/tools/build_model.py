"""Turn the tessellated CAD parts into sim/picrawler-model.bin.

Each part is assigned to a link (body, or leg i yaw / femur / tibia), moved
into that link's local frame (the frames the sim's leg chain uses), and
written as quantised triangles grouped by (link, material)."""
import json, re, struct, sys
import numpy as np

SRC, OUT = sys.argv[1], sys.argv[2]
P = json.load(open(f'{SRC}/parts.json'))
for p in P:
    z = np.load(f"{SRC}/{p['name']}.npz"); p['pos'] = z['pos'].astype(np.float64); p['tcol'] = z['col']

ZH = 102.0996   # femur axis height in the CAD model
by = {p['label']: p for p in P}
HIPS = {'FL': 'FLHip', 'FR': 'FRhip', 'RL': 'RLhip', 'RR': 'RRHip'}
KNEE = {'FL': 'FLknee', 'FR': 'FRknee', 'RL': 'RLknee', 'RR': 'RRknee'}
ANK = {'FL': 'FLankle', 'FR': 'FRankle', 'RL': 'RLankle', 'RR': 'RRankle'}
FOOT = {'FL': 'Front Left_Foot', 'FR': 'Front_Right_Foot', 'RL': 'Rear_Left_Foot', 'RR': 'Rear_Right_Foot'}
FEMUR = {'FL': 'Front_Left_Leg002', 'FR': 'Front_Right_Leg', 'RL': 'Rear_Left_Leg002', 'RR': 'Rear_Right_Leg002'}
HIPB = {'FL': 'Front_Left_Hip', 'FR': 'Front_Right_Hip', 'RL': 'Rear_Left_Hip', 'RR': 'Rear_Rght_Hip'}
SIM = {'FR': 0, 'FL': 1, 'RL': 2, 'RR': 3}   # sim leg order RF, LF, LR, RR

bbc = lambda p: p['pos'].mean(0)
hipC = np.array([bbc(by[HIPS[k]]) for k in HIPS])
cx, cy = hipC[:, 0].mean(), hipC[:, 1].mean()


def to3(v):   # CAD (x back, y right, z up) -> body three (x right, y up, z back)
    v = np.atleast_2d(v)
    return np.stack([v[:, 1] - cy, v[:, 2] - ZH, v[:, 0] - cx], 1)


# JJ's Robot HAT is a white board; the CAD draws it black on top, green underneath.
hat = by['Robohat']; tz = hat['pos'].reshape(-1, 3, 3)[:, :, 2].mean(1)
board = (tz > 140.5) & (tz < 142.4) & ((hat['tcol'] == (14, 14, 14)).all(1) | (hat['tcol'] == (0, 128, 0)).all(1))
hat['tcol'] = hat['tcol'].copy(); hat['tcol'][board] = (236, 236, 232)

for p in P: p['p3'] = to3(p['pos'])
c3 = lambda n: by[n]['p3'].mean(0)
UP = np.array([0, 1.0, 0])

frames = {}
for k in HIPS:
    H, K, A = c3(HIPS[k]), c3(KNEE[k]), c3(ANK[k])
    F = by[FOOT[k]]['p3']
    tip = F[np.linalg.norm(F - A, axis=1).argmax()]
    O = np.array([H[0], 0, H[2]])
    u = tip - O; u[1] = 0; u /= np.linalg.norm(u)
    z = np.cross(u, UP)
    Kp = K - np.dot(K - O, z) * z; Ap = A - np.dot(A - O, z) * z; tipp = tip - np.dot(tip - O, z) * z
    pitch = np.arctan2(np.dot(Ap - Kp, UP), np.dot(Ap - Kp, u))
    tib = np.arctan2(np.dot(tipp - Ap, UP), np.dot(tipp - Ap, u))
    R = lambda a: np.stack([np.cos(a) * u + np.sin(a) * UP, -np.sin(a) * u + np.cos(a) * UP, z])  # rows = local axes
    frames[k] = {'yaw': (O, np.stack([u, UP, z])), 'femur': (Kp, R(pitch)), 'tibia': (Ap, R(tib))}
    print(k, 'coxa', round(np.dot(Kp - O, u), 2), 'Kp.y', round(Kp[1], 2), 'femur', round(np.linalg.norm(Ap - Kp), 2),
          'tibia', round(np.linalg.norm(tipp - Ap), 2), 'yawdeg', round(np.degrees(np.arctan2(-u[2], u[0])), 1),
          'pitch', round(np.degrees(pitch), 1), 'knee', round(180 + np.degrees(tib - pitch), 1),
          'tip', (tipp - Ap).round(1), file=sys.stderr)

SCREW = re.compile(r'^(M\d|m\d|拉铆)')
JOINTS = ['yaw', 'femur', 'tibia']


def material(lab):
    if SCREW.match(lab) or lab in HIPS.values() or lab in KNEE.values() or lab in ANK.values(): return 'screw'
    if '舵机' in lab or 'servo' in lab.lower(): return 'servo'
    if '摇臂' in lab: return 'horn'
    if 'PVC' in lab: return 'plastic'
    if lab in ('Pi5', 'Robohat', 'Camera', 'Ultrasonic_sensor', 'Battery'): return 'vc'
    return 'alu'


def nearest_leg(pt):
    d = {k: np.hypot(*(pt[[0, 2]] - c3(HIPS[k])[[0, 2]])) for k in HIPS}
    return min(d, key=d.get)


assign = {}
for k in HIPS:
    assign[HIPS[k]] = (k, 'yaw'); assign[HIPB[k]] = (k, 'yaw')
    assign[KNEE[k]] = (k, 'yaw'); assign[FEMUR[k]] = (k, 'femur')
    assign[ANK[k]] = (k, 'tibia'); assign[FOOT[k]] = (k, 'tibia')
BODY_LABELS = {'Body_Base', 'Body_Top', 'Pi5', 'Robohat', 'Camera', 'Ultrasonic_sensor', 'Battery'}
for p in P:
    lab = p['label']
    if lab in assign or lab in BODY_LABELS or 'body_servo' in lab.lower(): continue
    c = p['p3'].mean(0)
    if '舵机' in lab:      # leg servo: the one at the femur axis rides the hip bracket, the knee one rides the femur
        k = nearest_leg(c)
        dK, dA = np.linalg.norm(c - c3(KNEE[k])), np.linalg.norm(c - c3(ANK[k]))
        assign[lab] = (k, 'femur')   # CAD shows both leg servos rigid with the femur bracket
    elif '摇臂' in lab:    # horn: belongs to the joint marker it sits on
        best = min(((np.linalg.norm(c - c3(m[k])), k, j) for k in HIPS for m, j in ((HIPS, 'yaw'), (KNEE, 'yaw'), (ANK, 'tibia'))))
        assign[lab] = (best[1], best[2]) if best[0] < 14 else None

# screws / spacers: copy the assignment of the nearest assigned or body part
solid = [p for p in P if not SCREW.match(p['label']) and 'PVC' not in p['label']]
for p in P:
    lab = p['label']
    if not (SCREW.match(lab) or 'PVC' in lab) or lab in assign: continue
    c = p['p3'].mean(0)
    best, who = 1e9, None
    for q in solid:
        d = np.min(np.linalg.norm(q['p3'][::3] - c, axis=1))
        if d < best: best, who = d, q['label']
    assign[lab] = assign.get(who)   # None -> body
    p['near'] = who

chunks = {}
for p in P:
    lab = p['label']
    a = assign.get(lab)
    if a is None:
        link, v = 'body', p['p3']
    else:
        k, j = a
        O, Rm = frames[k][j]
        v = (p['p3'] - O) @ Rm.T
        link = f'{SIM[k]}{j[0]}'
    mat = material(lab)
    key = (link, mat)
    ch = chunks.setdefault(key, {'v': [], 'c': []})
    ch['v'].append(v)
    if mat in ('vc', 'servo'):
        ch['c'].append(np.repeat(p['tcol'], 3, axis=0))

# Red "Metal Gear Pro" label on both broad faces of every servo, in link-local coords.
labels = []
for p in P:
    lab = p['label']
    if material(lab) != 'servo': continue
    a = assign.get(lab)
    if a is None: link, v = 'body', p['p3']
    else:
        O, Rm = frames[a[0]][a[1]]; v = (p['p3'] - O) @ Rm.T; link = f'{SIM[a[0]]}{a[1][0]}'
    c0 = v.mean(0); w, ax = np.linalg.eigh(np.cov((v - c0).T))
    n = ax[:, 0]                              # thinnest direction = the broad faces' normal
    e1 = np.cross(n, [0, 1, 0] if abs(n[1]) < 0.9 else [1, 0, 0]); e1 /= np.linalg.norm(e1); e2 = np.cross(n, e1)
    q = np.stack([(v - c0) @ e1, (v - c0) @ e2], 1)
    best = None
    for t in np.radians(np.arange(0, 180, 1.0)):      # min-area rectangle in the face plane
        r = q @ np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
        lo2, hi2 = r.min(0), r.max(0); ar = np.prod(hi2 - lo2)
        if best is None or ar < best[0]: best = (ar, t, lo2, hi2)
    _, t, lo2, hi2 = best
    d1 = np.cos(t) * e1 + np.sin(t) * e2; d2 = -np.sin(t) * e1 + np.cos(t) * e2
    if hi2[1] - lo2[1] > hi2[0] - lo2[0]: d1, d2, lo2, hi2 = d2, d1, lo2[::-1], hi2[::-1]
    m2 = (lo2 + hi2) / 2
    wn = (v - c0) @ n
    ax = np.stack([d1, d2, n]); lo = np.array([lo2[0], lo2[1], wn.min()]); hi = np.array([hi2[0], hi2[1], wn.max()])
    ctr = c0 + m2[0] * d1 + m2[1] * d2 + (wn.min() + wn.max()) / 2 * n
    # text reads upright with "up" toward the servo's output spline, which sits on the nearest joint
    if a is None: tf = lambda x: x
    else: tf = lambda x, O=O, Rm=Rm: (x - O) @ Rm.T
    J = min((tf(c3(m[k])) for k in HIPS for m in (HIPS, KNEE, ANK)), key=lambda j: np.linalg.norm(j - ctr))
    up = d2 if np.dot(J - ctr, d2) > 0 else -d2
    ax = np.stack([np.cross(up, n), up, n])
    labels.append({'link': link, 'c': ctr.round(2).tolist(), 'u': ax[0].round(4).tolist(), 'n': ax[2].round(4).tolist(),
                   'half': round(float(hi[2] - lo[2]) / 2, 2), 'len': round(float(hi[0] - lo[0]), 2), 'hgt': round(float(hi[1] - lo[1]), 2)})
print('labels', len(labels), labels[0], file=sys.stderr)

Q = 40.0   # quantisation: 1/40 mm
head, blobs = [], []
for (link, mat), ch in sorted(chunks.items()):
    v = np.concatenate(ch['v'])
    q = np.round(v * Q)
    assert np.abs(q).max() < 32767
    b = q.astype('<i2').tobytes()
    ent = {'link': link, 'mat': mat, 'n': len(v)}
    if ch['c']:
        c = np.concatenate(ch['c']).astype(np.uint8).tobytes()
        b += c + b'\0' * ((-len(c)) % 4); ent['vc'] = 1
    b += b'\0' * ((-len(b)) % 4)
    head.append(ent); blobs.append(b)
meta = {'q': Q, 'chunks': head, 'labels': labels,
        'src': 'SpiritualCreations42/PiCrawler-Upgrades PiCrawler.FCStd (MIT)'}
js = json.dumps(meta, separators=(',', ':')).encode()
js += b' ' * ((-len(js)) % 4)
with open(OUT, 'wb') as f:
    f.write(struct.pack('<I', len(js))); f.write(js)
    for b in blobs: f.write(b)
print('chunks', len(head), 'tris', sum(h['n'] for h in head) // 3, file=sys.stderr)
for p in P:
    if p['label'] not in BODY_LABELS and assign.get(p['label']) is None and not SCREW.match(p['label']):
        print('body:', p['label'], file=sys.stderr)
from collections import Counter
print(Counter(str(v) for v in assign.values()), file=sys.stderr)
