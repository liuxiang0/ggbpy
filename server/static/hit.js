/* ggbpy 命中测试与逆投影（2D/3D 命中、屏幕→世界逆投影、路径参数）（P2 前端拆分：从 app.js 抽出）。
 *
 * 用法（app.js）：
 *   var _hit = GGB_HIT.create({ get: _stateGet, sxp: sxp, syp: syp, camBasis3: camBasis3, proj3: proj3, pointInPoly: pointInPoly, distToSeg: distToSeg, conicPathPts: conicPathPts });
 *   之后同名函数由 app.js 保留薄包装，调用点无需改动。
 *
 * 状态：CHART_KINDS, COORD, EPSILON, cam, chartBoxes, cssH, cssW, elements, els3d, ortho3d, scale, view3dMode
 */
window.GGB_HIT = (function () {
  'use strict';

  function create(env) {
      var sxp = env.sxp;   // 由 app.js 注入（属于其他模块）

      var syp = env.syp;   // 由 app.js 注入（属于其他模块）

      var camBasis3 = env.camBasis3;   // 由 app.js 注入（属于其他模块）

      var proj3 = env.proj3;   // 由 app.js 注入（属于其他模块）

      var pointInPoly = env.pointInPoly;   // 由 app.js 注入（属于其他模块）

      var distToSeg = env.distToSeg;   // 由 app.js 注入（属于其他模块）

      var conicPathPts = env.conicPathPts;   // 由 app.js 注入（属于其他模块）

      function screenInPoly(px, py, pts) {
        var inside = false;
        for (var i = 0, j = pts.length - 1; i < pts.length; j = i++) {
          var xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
          if (((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / (yj - yi) + xi)) inside = !inside;
        }
        return inside;
      }

      function unproj3(sx, sy, z) {
        var COORD = env.get('COORD'), cam = env.get('cam'), cssH = env.get('cssH'), cssW = env.get('cssW'), ortho3d = env.get('ortho3d'), view3dMode = env.get('view3dMode');
        var W = cssW, H = cssH;
        var f = cam.r * 2.2;
        var pxScale = Math.min(W, H) * 0.42 / cam.r;
        var u = (sx - W / 2) / pxScale, v = (H / 2 - sy) / pxScale;
        // 斜二测逆投影：v = z + K·y（z 已知），u = x + K·y
        if (view3dMode === 'oblique') {
          var K = 0.3536;
          var yy = (v - (z - cam.tz)) / K;
          var xx = u - K * yy;
          return [xx + cam.tx, yy + cam.ty, z];
        }
        var b = camBasis3();
        var cp = b.up[2], sp = b.dir[2];
        var xc, yc, zc;
        if (ortho3d) {
          // 正交：z_cam 由平面约束直接解（dir_z = sp）
          if (Math.abs(sp) < COORD) {
            zc = 0;
          } else {
            zc = ((z - cam.tz) - v * cp) / sp;
          }
          xc = u; yc = v;
        } else {
          var denom = (z - cam.tz) + (f + cam.r) * sp;
          if (Math.abs(denom) < COORD) {
            xc = u; yc = v; zc = 0;
          } else {
            var s = (v * cp + f * sp) / denom;
            s = Math.max(0.05, Math.min(20, s));
            xc = u / s; yc = v / s; zc = f / s - f - cam.r;
          }
        }
        var d0 = [xc * b.right[0] + yc * b.up[0] + zc * b.dir[0],
                  xc * b.right[1] + yc * b.up[1] + zc * b.dir[1],
                  xc * b.right[2] + yc * b.up[2] + zc * b.dir[2]];
        return [d0[0] + cam.tx, d0[1] + cam.ty, z];
      }

      function hitObject3d(sx, sy) {
        var els3d = env.get('els3d');
        var best = null, bestD = 12;
        for (var i = 0; i < els3d.length; i++) {
          var e = els3d[i];
          if (e.visible === false) continue;
          if (e.kind === 'point') {
            var pr = proj3([e.x, e.y, e.z]);
            var dd = Math.hypot(pr.x - sx, pr.y - sy);
            if (dd <= 12 && dd < bestD) { bestD = dd; best = e; }
            continue;
          }
          var dt = e.data || {};
          var pts3 = [];
          if (e.objtype === 'polyhedron' || e.objtype === 'cube') {
            var vs = dt.verts || [];
            for (var ei = 0; ei < (dt.edges || []).length; ei++) {
              var edg = dt.edges[ei];
              var p1 = proj3(vs[edg[0]]), p2 = proj3(vs[edg[1]]);
              var d2 = distToSeg(sx, sy, p1.x, p1.y, p2.x, p2.y);
              if (d2 <= 10 && d2 < bestD) { bestD = d2; best = e; }
            }
            // 面内部也可拾取（拖动入口 hitObjectForDrag3d 已有；这里让点击选中也一致）
            for (var fci = 0; fci < (dt.faces || []).length; fci++) {
              var fpoly = [], fIdx = dt.faces[fci];
              for (var fvi = 0; fvi < fIdx.length; fvi++) {
                var fpr = proj3(vs[fIdx[fvi]]);
                fpoly.push([fpr.x, fpr.y]);
              }
              if (screenInPoly(sx, sy, fpoly)) { bestD = 0; best = e; break; }
            }
          } else if (e.objtype === 'plane') {
            var a3 = [dt.ax, dt.ay, dt.az], u3 = [dt.ux, dt.uy, dt.uz], v3 = [dt.vx, dt.vy, dt.vz];
            var quad = [[a3[0], a3[1], a3[2]],
                        [a3[0] + u3[0], a3[1] + u3[1], a3[2] + u3[2]],
                        [a3[0] + u3[0] + v3[0], a3[1] + u3[1] + v3[1], a3[2] + u3[2] + v3[2]],
                        [a3[0] + v3[0], a3[1] + v3[1], a3[2] + v3[2]]];
            var pquad = [];
            for (var qi = 0; qi < 4; qi++) {
              var pa = proj3(quad[qi]), pb = proj3(quad[(qi + 1) % 4]);
              pquad.push([pa.x, pa.y]);
              var dq = distToSeg(sx, sy, pa.x, pa.y, pb.x, pb.y);
              if (dq <= 10 && dq < bestD) { bestD = dq; best = e; }
            }
            if (screenInPoly(sx, sy, pquad)) { bestD = 0; best = e; }
          } else if (e.objtype === 'segment') {
            var s1 = proj3([dt.x1, dt.y1, dt.z1]), s2 = proj3([dt.x2, dt.y2, dt.z2]);
            var ds = distToSeg(sx, sy, s1.x, s1.y, s2.x, s2.y);
            if (ds <= 10 && ds < bestD) { bestD = ds; best = e; }
          } else if (e.objtype === 'sphere') {
            // 球：按经/纬线框采样后取屏幕最近距离
            var sc = [dt.cx, dt.cy, dt.cz], sr = dt.r;
            var latN2 = 12, longN2 = 24;
            for (var la = 0; la < latN2; la++) {
              for (var lo2 = 0; lo2 < longN2; lo2++) {
                var phA = Math.PI * la / latN2, phB = Math.PI * (la + 1) / latN2;
                var thA = 2 * Math.PI * lo2 / longN2, thB = 2 * Math.PI * (lo2 + 1) / longN2;
                var pA = [sc[0] + sr * Math.sin(phA) * Math.cos(thA), sc[1] + sr * Math.cos(phA), sc[2] + sr * Math.sin(phA) * Math.sin(thA)];
                var pB = [sc[0] + sr * Math.sin(phA) * Math.cos(thB), sc[1] + sr * Math.cos(phA), sc[2] + sr * Math.sin(phA) * Math.sin(thB)];
                var pC = [sc[0] + sr * Math.sin(phB) * Math.cos(thB), sc[1] + sr * Math.cos(phB), sc[2] + sr * Math.sin(phB) * Math.sin(thB)];
                var prA = proj3(pA), prB = proj3(pB), prC = proj3(pC);
                var dS = Math.min(distToSeg(sx, sy, prA.x, prA.y, prB.x, prB.y),
                                  distToSeg(sx, sy, prB.x, prB.y, prC.x, prC.y));
                if (dS <= 10 && dS < bestD) { bestD = dS; best = e; }
              }
            }
            var cpr = proj3([sc[0], sc[1], sc[2]]);
            var crad = sr * Math.min(env.get('cssW'), env.get('cssH')) * 0.42 / env.get('cam').r;
            if (Math.hypot(cpr.x - sx, cpr.y - sy) <= crad) { bestD = 0; best = e; }
          } else if (e.objtype === 'line2d' || e.objtype === 'line3d') {
            var l1 = proj3([dt.x1, dt.y1, dt.z1 || 0]), l2 = proj3([dt.x2, dt.y2, dt.z2 || 0]);
            var dl = distToSeg(sx, sy, l1.x, l1.y, l2.x, l2.y);
            if (dl <= 10 && dl < bestD) { bestD = dl; best = e; }
          } else if (e.objtype === 'vector2d') {
            var v1 = proj3([dt.sx, dt.sy, dt.sz || 0]);
            var v2 = proj3([dt.sx + dt.dx, dt.sy + dt.dy, (dt.sz || 0) + (dt.dz || 0)]);
            var dv = distToSeg(sx, sy, v1.x, v1.y, v2.x, v2.y);
            if (dv <= 10 && dv < bestD) { bestD = dv; best = e; }
          } else if (e.objtype === 'circle2d') {
            var cc = [dt.cx || 0, dt.cy || 0, dt.cz || 0], cr = dt.r || 0, prevC2 = null;
            for (var ci2b = 0; ci2b <= 48; ci2b++) {
              var th2b = 2 * Math.PI * ci2b / 48;
              var prc = proj3([cc[0] + cr * Math.cos(th2b), cc[1] + cr * Math.sin(th2b), cc[2]]);
              if (prevC2) {
                var dc2 = distToSeg(sx, sy, prevC2.x, prevC2.y, prc.x, prc.y);
                if (dc2 <= 10 && dc2 < bestD) { bestD = dc2; best = e; }
              }
              prevC2 = prc;
            }
          } else if (e.objtype === 'circle3d') {
            var c3c = [dt.cx, dt.cy, dt.cz], u3c = dt.u || [1, 0, 0], v3c = dt.v || [0, 1, 0], prevC3 = null;
            for (var ci3b = 0; ci3b <= 64; ci3b++) {
              var th3b = 2 * Math.PI * ci3b / 64;
              var pt3b = [c3c[0] + dt.r * (Math.cos(th3b) * u3c[0] + Math.sin(th3b) * v3c[0]),
                          c3c[1] + dt.r * (Math.cos(th3b) * u3c[1] + Math.sin(th3b) * v3c[1]),
                          c3c[2] + dt.r * (Math.cos(th3b) * u3c[2] + Math.sin(th3b) * v3c[2])];
              var prc3 = proj3(pt3b);
              if (prevC3) {
                var dc3 = distToSeg(sx, sy, prevC3.x, prevC3.y, prc3.x, prc3.y);
                if (dc3 <= 10 && dc3 < bestD) { bestD = dc3; best = e; }
              }
              prevC3 = prc3;
            }
          } else if (e.objtype === 'polygon2d' || e.objtype === 'section') {
            var ppts = dt.pts || [], ppoly2 = [];
            for (var ppi = 0; ppi < ppts.length; ppi++) {
              ppoly2.push([proj3(ppts[ppi]).x, proj3(ppts[ppi]).y]);
            }
            for (var ppe = 0; ppe < ppoly2.length; ppe++) {
              var ppa = ppoly2[ppe], ppb = ppoly2[(ppe + 1) % ppoly2.length];
              var dpp = distToSeg(sx, sy, ppa[0], ppa[1], ppb[0], ppb[1]);
              if (dpp <= 10 && dpp < bestD) { bestD = dpp; best = e; }
            }
            if (screenInPoly(sx, sy, ppoly2)) { bestD = 0; best = e; }
          } else if (e.objtype === 'polyline2d' || e.objtype === 'curve3d') {
            var segs3 = e.objtype === 'curve3d' ? (dt.segs || []) : [];
            if (e.objtype === 'polyline2d') {
              var pls = dt.pts || [];
              for (var pli = 0; pli + 1 < pls.length; pli++) segs3.push([pls[pli], pls[pli + 1]]);
            }
            for (var si2 = 0; si2 < segs3.length; si2++) {
              var q1 = proj3(segs3[si2][0]), q2 = proj3(segs3[si2][1]);
              var dq2 = distToSeg(sx, sy, q1.x, q1.y, q2.x, q2.y);
              if (dq2 <= 10 && dq2 < bestD) { bestD = dq2; best = e; }
            }
          }
        }
        return best;
      }

      function nearestPathParam(obj, wx, wy) {
        var EPSILON = env.get('EPSILON');
        if (!obj) return null;
        if (obj.kind === 'segment') {
          var dx = obj.x2 - obj.x1, dy = obj.y2 - obj.y1, l2 = dx * dx + dy * dy;
          var t = l2 ? ((wx - obj.x1) * dx + (wy - obj.y1) * dy) / l2 : 0;
          return Math.max(0, Math.min(1, t));
        }
        if (obj.kind === 'circle') {
          var ang = Math.atan2(wy - obj.cy, wx - obj.cx);
          var a = ((ang % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
          return a / (Math.PI * 2);
        }
        if (obj.kind === 'arc') {
          var ang2 = Math.atan2(wy - obj.cy, wx - obj.cx);
          var span = obj.ang2 - obj.ang1;
          var tt = (ang2 - obj.ang1) / span;
          return Math.max(0, Math.min(1, tt));
        }
        if (obj.kind === 'line') {
          var a = obj.a, b = obj.b, c = obj.c, denom = a * a + b * b;
          if (denom < EPSILON) return 0.5;
          var spr = Math.sqrt(denom);
          var px = -a * c / denom, py = -b * c / denom;
          var s = (wx - px) * (-b / spr) + (wy - py) * (a / spr);  // 沿方向投影
          return Math.max(0, Math.min(1, s / 60 + 0.5));
        }
        if (obj.kind === 'ray') {
          var el = Math.hypot(obj.dx, obj.dy);
          var s = ((wx - obj.ox) * obj.dx + (wy - obj.oy) * obj.dy) / (el * el);
          return Math.max(0, Math.min(1, (s * el) / 20));
        }
        if (obj.kind === 'polyline' && obj.pts && obj.pts.length >= 2) {
          var bpl = null, bplD = 1e18, bplT = 0, cumpl = 0, totpl = 0;
          for (var pli2 = 0; pli2 + 1 < obj.pts.length; pli2++) {
            var ax2 = obj.pts[pli2][0], ay2 = obj.pts[pli2][1];
            var bx2 = obj.pts[pli2 + 1][0], by2 = obj.pts[pli2 + 1][1];
            var lx2 = bx2 - ax2, ly2 = by2 - ay2, lpl = Math.hypot(lx2, ly2);
            var tpl = lpl ? ((wx - ax2) * lx2 + (wy - ay2) * ly2) / (lpl * lpl) : 0;
            tpl = Math.max(0, Math.min(1, tpl));
            var qpl = Math.hypot(wx - (ax2 + tpl * lx2), wy - (ay2 + tpl * ly2));
            if (qpl < bplD) { bplD = qpl; bplT = cumpl + tpl * lpl; }
            cumpl += lpl;
            totpl += lpl;
          }
          return totpl > 0 ? bplT / totpl : 0;
        }
        if (obj.kind === 'polygon' && obj.pts && obj.pts.length >= 3) {
          var best = null, bestD = 1e18, bestT = 0, cum = 0, total = 0;
          var segs = [];
          for (var i = 0; i < obj.pts.length; i++) {
            var j = (i + 1) % obj.pts.length;
            var ln = Math.hypot(obj.pts[j][0] - obj.pts[i][0], obj.pts[j][1] - obj.pts[i][1]);
            segs.push([i, j, ln]);
            total += ln;
          }
          for (var k = 0; k < segs.length; k++) {
            var sd = segs[k], i0 = sd[0], j0 = sd[1], ln = sd[2];
            var x1 = obj.pts[i0][0], y1 = obj.pts[i0][1], x2 = obj.pts[j0][0], y2 = obj.pts[j0][1];
            var ddx = x2 - x1, ddy = y2 - y1, l2 = ddx * ddx + ddy * ddy;
            var t = l2 ? ((wx - x1) * ddx + (wy - y1) * ddy) / l2 : 0;
            t = Math.max(0, Math.min(1, t));
            var qx = x1 + t * ddx, qy = y1 + t * ddy;
            var d = Math.hypot(wx - qx, wy - qy);
            if (d < bestD) { bestD = d; bestT = cum + t * ln; }
            cum += ln;
          }
          return total > 0 ? bestT / total : 0;
        }
        return null;
      }

      function hitObject(sx, sy, kinds) {
        var CHART_KINDS = env.get('CHART_KINDS'), chartBoxes = env.get('chartBoxes'), elements = env.get('elements'), scale = env.get('scale');
        for (var i = 0; i < elements.length; i++) {
          var e = elements[i];
          if (kinds.indexOf(e.kind) === -1) continue;
          if (e.kind === 'point') {
            var dx = sxp(e.x) - sx, dy = syp(e.y) - sy;
            if (dx * dx + dy * dy <= 81) return e.label;
          } else if (e.kind === 'segment') {
            if (distToSeg(sx, sy, sxp(e.x1), syp(e.y1), sxp(e.x2), syp(e.y2)) <= 10) return e.label;
          } else if (e.kind === 'line' || e.kind === 'ray') {
            if (e.seg && distToSeg(sx, sy, sxp(e.seg[0]), syp(e.seg[1]), sxp(e.seg[2]), syp(e.seg[3])) <= 10) return e.label;
          } else if (e.kind === 'circle') {
            var d = Math.hypot(sxp(e.cx) - sx, syp(e.cy) - sy);
            if (Math.abs(d - e.r * scale) <= 10) return e.label;
          } else if (e.kind === 'vector') {
            if (distToSeg(sx, sy, sxp(e.sx || 0), syp(e.sy || 0), sxp((e.sx || 0) + e.dx), syp((e.sy || 0) + e.dy)) <= 14) return e.label;
          } else if (e.kind === 'arc') {
            var arD = Math.hypot(sxp(e.cx) - sx, syp(e.cy) - sy);
            if (Math.abs(arD - e.r * scale) <= 10) return e.label;
          } else if (e.kind === 'polygon' && e.pts && e.pts.length >= 3) {
            for (var pli = 0; pli < e.pts.length; pli++) {
              var pj = (pli + 1) % e.pts.length;
              if (distToSeg(sx, sy, sxp(e.pts[pli][0]), syp(e.pts[pli][1]), sxp(e.pts[pj][0]), syp(e.pts[pj][1])) <= 10) return e.label;
            }
            // 点击多边形内部任意点也可选中（射线法）
            if (pointInPoly(sx, sy, e.pts)) return e.label;
          } else if (e.kind === 'polyline' && e.pts && e.pts.length >= 2) {
            for (var qli = 0; qli + 1 < e.pts.length; qli++) {
              if (distToSeg(sx, sy, sxp(e.pts[qli][0]), syp(e.pts[qli][1]),
                            sxp(e.pts[qli + 1][0]), syp(e.pts[qli + 1][1])) <= 10) return e.label;
            }
          } else if (e.kind === 'image' && e.corners && e.corners.length === 4) {
            if (pointInPoly(sx, sy, e.corners)) return e.label;
          } else if (e.kind === 'function' && e.samples) {
            var prevF = null;
            for (var fi2 = 0; fi2 < e.samples.length; fi2++) {
              var fy = e.samples[fi2][1];
              if (fy === null || !isFinite(fy)) { prevF = null; continue; }
              var fpt = [sxp(e.samples[fi2][0]), syp(fy)];
              if (prevF && distToSeg(sx, sy, prevF[0], prevF[1], fpt[0], fpt[1]) <= 10) return e.label;
              if (!prevF && Math.hypot(fpt[0] - sx, fpt[1] - sy) <= 10) return e.label;
              prevF = fpt;
            }
          } else if (e.kind === 'parametric' || e.kind === 'polar') {
            for (var pi2b = 0; pi2b < (e.pts || []).length; pi2b++) {
              if (Math.hypot(sxp(e.pts[pi2b][0]) - sx, syp(e.pts[pi2b][1]) - sy) <= 10) return e.label;
            }
          } else if (e.kind === 'implicit' && e.segs) {
            for (var isi2 = 0; isi2 < e.segs.length; isi2++) {
              if (distToSeg(sx, sy, sxp(e.segs[isi2][0]), syp(e.segs[isi2][1]), sxp(e.segs[isi2][2]), syp(e.segs[isi2][3])) <= 10) return e.label;
            }
          } else if (e.kind === 'conic' && e.segs) {
            for (var csi = 0; csi < e.segs.length; csi++) {
              if (distToSeg(sx, sy, sxp(e.segs[csi][0]), syp(e.segs[csi][1]), sxp(e.segs[csi][2]), syp(e.segs[csi][3])) <= 10) return e.label;
            }
          } else if (CHART_KINDS.indexOf(e.kind) !== -1) {
            // 统计图：整张图一个命中盒（绘制时记录），拖拽/选中都按整体处理
            var cb = chartBoxes[e.label];
            if (cb && sx >= cb.x0 - 2 && sx <= cb.x1 + 2 && sy >= cb.y0 - 2 && sy <= cb.y1 + 2) return e.label;
          } else if (e.kind === 'conic' && conicPathPts(e)) {
            var cpath = conicPathPts(e);
            for (var cpi = 0; cpi < cpath.length; cpi++) {
              var cpc = cpath[cpi];
              for (var cq = 0; cq + 1 < cpc.length; cq++) {
                if (distToSeg(sx, sy, sxp(cpc[cq][0]), syp(cpc[cq][1]), sxp(cpc[cq + 1][0]), syp(cpc[cq + 1][1])) <= 10) return e.label;
              }
            }
          }
        }
        return null;
      }

    return {
      unproj3: unproj3,
      hitObject3d: hitObject3d,
      nearestPathParam: nearestPathParam,
      hitObject: hitObject,
    };
  }

  return { create: create };
})();
