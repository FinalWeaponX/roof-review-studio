"""Editable pixel-edge roof outlines from the original WHU binary mask.

Coordinates refer to pixel edges; (width,height) is a valid edge point. A
polygon carries every enclosed zero-valued ring in 'holes'. Curves are fitted
only when supported by distributed curvature; unresolved spans stay straight
between the retained vertices. A clipped contour ends on the tile boundary.
"""
import hashlib
import json
from math import atan2, ceil, cos, dist, hypot, pi, sin, sqrt

from PIL import Image

from whu_annotations import _validate
from whu_preprocess import hole_point, mask_boundary_rings, simplify_chain, twice_area
from workflow import point_in_ring


METHOD = "whu-mask-native-contours-v1"
LINE_TOLERANCE = 1.4


def _straight(ring):
    return {"vertices": [list(p) for p in ring],
            "edges": [{"line_type": "straight", "relays": []} for _ in ring]}


def _box(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _touches(bounds, size):
    return bounds[0] == 0 or bounds[1] == 0 or bounds[2] == size[0] or bounds[3] == size[1]


def _circle_controls(cx, cy, radius, theta, sweep):
    # Space controls by curvature. Sampling an arc at this spacing has under
    # half a native pixel of chord sag, even before the editor interpolates it.
    steps = max(2, ceil(abs(sweep) * radius / sqrt(4 * radius)))
    return [[round(cx + radius*cos(theta+sweep*i/steps), 3),
             round(cy + radius*sin(theta+sweep*i/steps), 3)] for i in range(1, steps)]


def _circle(ring, box):
    left, top, right, bottom = box
    a, b = (right-left)/2, (bottom-top)/2
    if min(a,b) < 8 or abs(a-b) > 1.5:
        return None
    cx, cy = (right+left)/2, (top+bottom)/2
    # Check the vertices AND midpoints of long straight runs. Sampling only
    # vertices would mistake a regular polygon on a circle for a curved roof.
    distances = []
    for (x,y),(xx,yy) in zip(ring,ring[1:]+ring[:1]):
        distances.extend((hypot(x-cx,y-cy), hypot((x+xx)/2-cx,(y+yy)/2-cy)))
    radius = sum(distances)/len(distances)
    if (max(abs(d-radius) for d in distances) > 1.45
            or sum((d-radius)**2 for d in distances) > len(distances)*0.57**2
            or abs(abs(twice_area(ring))/(2*pi*radius*radius)-1) > 0.075):
        return None
    # Require rounded directions around the perimeter: reject a small octagon
    # with long, perfectly level facets even when radial errors are subpixel.
    if max(dist(p,q) for p,q in zip(ring,ring[1:]+ring[:1])) > 3.8*sqrt(radius):
        return None
    step = pi/2 if twice_area(ring)>0 else -pi/2
    angles = [-pi/2 + i*step for i in range(4)]
    vs = [[round(cx+radius*cos(t),3),round(cy+radius*sin(t),3)] for t in angles]
    return {"vertices":vs,"edges":[{"line_type":"curve",
            "relays":_circle_controls(cx,cy,radius,t,step)} for t in angles]}


def _canonical_knots(ring, size, tolerance):
    # Choose distant seed points in coordinate space, not half the number of
    # stair corners. The long smooth portions need few points of their own.
    a = min(range(len(ring)),key=lambda i:(ring[i][0],ring[i][1]))
    b = max(range(len(ring)),key=lambda i: dist(ring[i],ring[a]))
    pinned = {a,b}
    for i,(p,q) in enumerate(zip(ring,ring[1:]+ring[:1])):
        if ((p[0]==q[0] and p[0] in (0,size[0])) or
                (p[1]==q[1] and p[1] in (0,size[1]))):
            pinned.update((i,(i+1)%len(ring)))
    breaks=sorted(pinned)
    knots=[]
    for i,j in zip(breaks,breaks[1:]+[breaks[0]]):
        chain=ring[i:j+1] if j>i else ring[i:]+ring[:j+1]
        knots.extend(simplify_chain(chain,tolerance)[:-1])
    if len(knots)<3 or not twice_area(knots):
        return ring[:]
    # Remove a seed point that merely splits one rasterized diagonal.
    for forced in (ring[a],ring[b]):
        if len(knots)<=3 or forced not in knots or forced[0] in (0,size[0]) or forced[1] in (0,size[1]):
            continue
        idx=knots.index(forced)
        before,after=knots[idx-1],knots[(idx+1)%len(knots)]
        i,j=ring.index(before),ring.index(after)
        chain=ring[i:j+1] if j>i else ring[i:]+ring[:j+1]
        if len(simplify_chain(chain,tolerance))==2:
            knots.pop(idx)
    if tolerance == LINE_TOLERANCE:
        # At the ends of long diagonals RDP can leave a tiny extra sliver:
        # the join is shallow and the entire raster run still lies within
        # two pixels of the longer chord. Restrict this to near-corner bevels
        # of strongly unequal length, preserving reversals and narrow notches.
        changed=True
        while changed and len(knots)>3:
            changed=False
            for i,p in enumerate(knots):
                a,c=knots[i-1],knots[(i+1)%len(knots)]
                if p[0] in (0,size[0]) or p[1] in (0,size[1]):
                    continue
                u,v=dist(a,p),dist(p,c)
                if min(u,v)>9 or max(u,v)<3*min(u,v):
                    continue
                bend=_turn(a,p,c)
                side=(_turn(p,c,knots[(i+2)%len(knots)]) if u>v
                      else _turn(knots[i-2],a,p))
                if abs(bend)>.54 or bend*side<=0 or abs(side)<.78:
                    continue
                aa,cc=ring.index(a),ring.index(c)
                arc=ring[aa:cc+1] if cc>aa else ring[aa:]+ring[:cc+1]
                if len(simplify_chain(arc,1.9))==2:
                    knots.pop(i)
                    changed=True
                    break
    return knots


def _arc(chain, size):
    # One-parameter circle constrained by the two edge anchors. Require an
    # arc spanning many samples, large sag, consistent turn and low residual.
    x0,y0=chain[0]; x1,y1=chain[-1]
    chord=hypot(x1-x0,y1-y0)
    if chord<12:
        return None
    if _touches(_box(chain[1:-1]),size):
        return None
    nx,ny=(y0-y1)/chord,(x1-x0)/chord
    mx,my=(x0+x1)/2,(y0+y1)/2
    samples=list(chain)
    samples.extend(((x+xx)/2,(y+yy)/2) for (x,y),(xx,yy) in zip(chain,chain[1:])
                   if abs(x-xx)+abs(y-yy)>=4)
    numerator=denominator=0.0
    for x,y in samples:
        dx,dy=x-mx,y-my
        normal=dx*nx+dy*ny
        numerator+=normal*(dx*dx+dy*dy-chord*chord/4)
        denominator+=2*normal*normal
    if denominator < 1e-8:
        return None
    offset=numerator/denominator;cx,cy=mx+offset*nx,my+offset*ny
    radius=hypot(chord/2,offset)
    if radius<8 or radius-abs(offset)<2.25:
        return None
    theta=atan2(y0-cy,x0-cx)
    sweep=(atan2(y1-cy,x1-cx)-theta+pi)%(2*pi)-pi
    if not pi/7 <= abs(sweep) <= pi*.72:
        return None
    errors=[abs(hypot(x-cx,y-cy)-radius) for x,y in samples]
    if max(errors)>1.42 or sum(e*e for e in errors)>len(errors)*.63**2:
        return None
    # A straight span followed by a kink can fit a circle at the vertices.
    # Demand support over the whole angular interval, in traversal order.
    last=0.0
    for x,y in chain:
        angle=(atan2(y-cy,x-cx)-theta+pi)%(2*pi)-pi
        phase=angle/sweep
        if phase<last-1.5/(abs(sweep)*radius) or phase>1+1.5/(abs(sweep)*radius):
            return None
        last=max(last,phase)
    return _circle_controls(cx,cy,radius,theta,sweep)


def _turn(a,b,c):
    ux,uy=b[0]-a[0],b[1]-a[1];vx,vy=c[0]-b[0],c[1]-b[1]
    return atan2(ux*vy-uy*vx,ux*vx+uy*vy)


def _fit_ring(ring, size):
    box=_box(ring)
    if not _touches(box,size):
        rounded=_circle(ring,box)
        if rounded:
            return rounded
    if min(box[2]-box[0],box[3]-box[1])<4:
        return _straight(ring)
    knots=_canonical_knots(ring,size,LINE_TOLERANCE)
    if len(knots)<5:
        return _straight(knots)
    turns=[_turn(knots[i-1],p,knots[(i+1)%len(knots)]) for i,p in enumerate(knots)]
    anchor=max(range(len(knots)),key=lambda i:abs(turns[i]))
    knots=knots[anchor:]+knots[:anchor]
    turns=turns[anchor:]+turns[:anchor]
    lookup={p:i for i,p in enumerate(ring)}
    starts=[lookup[p] for p in knots]
    vertices=[];edges=[];i=0;n=len(knots)
    while i<n:
        vertices.append(list(knots[i]))
        best=None;end=i+1
        # Inspect only runs with gradual turns all in one direction. A sharp
        # change or a sign reversal marks a corner to retain, including concavities.
        sign=0
        for j in range(i+2,min(n,i+12)+1):
            angle=turns[j-1]
            if abs(angle)>.70 or sign*angle < -.05:
                break
            if abs(angle)>.05 and not sign:
                sign=1 if angle>0 else -1
            if j-i<3 or n-(j-i)<2:
                continue
            a,b=starts[i],starts[j%n]
            chain=ring[a:b+1] if b>a else ring[a:]+ring[:b+1]
            relays=_arc(chain,size)
            if relays:
                best=relays;end=j
        edges.append({"line_type":"curve" if best else "straight","relays": best or []})
        i=end
    if len(vertices)<3:
        return _straight(knots)
    return {"vertices":vertices,"edges":edges}


def _identity(outer, holes):
    """Keep a building's ID when traversal order or the fitting method changes."""
    def canonical(points):
        first=points.index(min(points))
        return points[first:]+points[:first]
    raw=[canonical(outer),sorted(canonical(h) for h in holes)]
    signature=hashlib.sha256(json.dumps(raw,separators=(",",":")).encode("ascii")).hexdigest()
    return "auto-"+signature[:24]


def _finer(ring,size):
    for tolerance in (.85,.5):
        yield _straight(_canonical_knots(ring,size,tolerance))
    exact=_straight(ring)
    exact["pixel_edge_fallback"]=True
    yield exact


def _family(shape, outside, holes, size):
    """Keep fitted neighbours when only a narrow neck or one inner ring fails."""
    coordinates=[outside,*holes]
    fitted=[_fit_ring(ring,size) for ring in coordinates]
    def install(paths):
        shape.update(paths[0],holes=paths[1:])
    install(fitted)
    try:
        _validate(shape,*size)
        return shape
    except ValueError:
        pass

    # Start from valid grid geometry. Restore the fitted exterior, then each
    # fitted hole separately. A candidate must contain the still-exact holes.
    chosen=[_straight(r) for r in coordinates]
    for i,ring in enumerate(coordinates):
        for candidate in (fitted[i], *_finer(ring,size)):
            chosen[i]=candidate
            install(chosen)
            try:
                _validate(shape,*size)
                break
            except ValueError:
                if candidate.get("pixel_edge_fallback"):
                    raise
    if any(path.get("pixel_edge_fallback") for path in chosen):
        shape["pixel_edge_fallback"]=True
    return shape


def trace_mask(mask):
    """Return one editable, pending suggestion per 4-connected exterior.

    Each edge joins consecutive 'vertices'; its ordered 'relays' are interior
    points of that edge. Holes use the same ring format inside their parent.
    Labels are suggestions from the raster; touching buildings may be merged
    in the source, and genuinely subpixel notches are not identifiable.
    """
    if not isinstance(mask, Image.Image):
        raise TypeError("Expected a PIL binary mask")
    if mask.mode=="P":
        mask=Image.frombytes("L",mask.size,mask.tobytes())
    elif mask.mode!="L":
        if mask.mode!="1":
            raise ValueError("Expected a single-channel binary mask")
        mask=mask.convert("L")
    values={v for n,v in (mask.getcolors(256) or []) if n}
    if not (values <= {0,1} or values <= {0,255}):
        raise ValueError("Expected 0/1 or 0/255 mask values")
    rings=mask_boundary_rings(mask)
    shells=[];voids=[]
    for ring in rings:
        area=twice_area(ring)
        if area>0:
            shells.append((ring,area,_box(ring),[]))
        elif area<0:
            voids.append(ring)
    for hole in voids:
        x,y=hole_point(hole)
        parents=[entry for entry in shells if entry[2][0]<x<entry[2][2] and entry[2][1]<y<entry[2][3]
                 and point_in_ring((x,y),entry[0])]
        if not parents:
            raise ValueError("Cannot assign an enclosed mask boundary to an exterior")
        min(parents,key=lambda entry:entry[1])[3].append(hole)
    result=[]
    for outer,_,bounds,holes in shells:
        shape={"id":_identity(outer,holes),"kind":"polygon","source_layer":"mask","origin":"auto_mask",
               "method":METHOD,"clipped":_touches(bounds,mask.size)}
        result.append(_family(shape,outer,holes,mask.size))
    return result
