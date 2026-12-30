"""Matematica delle pose, col CONTRASTO: ogni proprieta' e' provata insieme alla formula sbagliata che deve cadere.

`test_math3d.py` ha le risposte note scritte a mano e il killer del v1. Qui ci sono proprieta' su pose a caso
(seme fisso), ognuna con la sua variante sbagliata plausibile: se la variante sbagliata passasse, il controllo
sarebbe cieco. NON provato qui: che Maya legga la matrice come dichiarato (misurato in Maya 2026 col banco F1.1,
non in 2024/2025).
"""

import math
import random

import numpy as np
import pytest

from magicam import math3d as m3
from magicam.math3d import Transform, apply_anchor

N = 200
TOL = 1e-9


def random_quat(rng: random.Random) -> m3.Quat:
    return m3.quat_normalize((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)))


def random_transform(rng: random.Random, reach: float = 3.0) -> Transform:
    return Transform(
        pos=(rng.uniform(-reach, reach), rng.uniform(-reach, reach), rng.uniform(-reach, reach)),
        quat=random_quat(rng),
    )


def same_pose(a: Transform, b: Transform, tol: float = 1e-9) -> bool:
    return bool(np.allclose(a.pos, b.pos, atol=tol)) and m3.quat_angle(a.quat, b.quat) < 1e-7


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


# --- angoli di Eulero: quelli che finiscono nelle chiavi di una take -----------------------------------------------


def test_euler_xyz_rebuilds_the_rotation_and_the_reversed_order_does_not():
    """rotateOrder xyz di Maya = R = Rz·Ry·Rx. L'ordine rovesciato (Rx·Ry·Rz) deve dare un'ALTRA rotazione."""
    rng = random.Random(20261230)
    worst_right, wrong_caught = 0.0, 0
    for _ in range(N):
        q = random_quat(rng)
        rx, ry, rz = (math.radians(d) for d in m3.quat_to_euler_xyz_deg(q))
        target = np.array(m3.quat_to_mat3(q))
        right = rot_z(rz) @ rot_y(ry) @ rot_x(rx)
        wrong = rot_x(rx) @ rot_y(ry) @ rot_z(rz)
        worst_right = max(worst_right, float(np.abs(right - target).max()))
        wrong_caught += int(np.abs(wrong - target).max() > 1e-3)
    assert worst_right < 1e-9
    assert wrong_caught > 0.95 * N  # il controllo distingue i due ordini su quasi tutte le pose


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_euler_at_gimbal_lock_still_rebuilds_the_rotation(sign):
    # ry = ±90: rx e rz non sono unici, ma la rotazione ricostruita deve essere la stessa
    q = m3.quat_mul(
        m3.quat_from_axis_angle((0.0, 1.0, 0.0), sign * math.pi / 2),
        m3.quat_from_axis_angle((1.0, 0.0, 0.0), math.radians(33)),
    )
    rx, ry, rz = (math.radians(d) for d in m3.quat_to_euler_xyz_deg(q))
    assert abs(abs(ry) - math.pi / 2) < 1e-9
    assert np.allclose(rot_z(rz) @ rot_y(ry) @ rot_x(rx), np.array(m3.quat_to_mat3(q)), atol=1e-6)


# --- calibrazione: conta solo il moto DOPO, non dove il telefono stava ---------------------------------------------


def wrong_relative_motion(calib: Transform, phone: Transform) -> Transform:
    """La formula con l'ordine rovesciato: phone ∘ calib⁻¹ (moto nel telaio del MONDO di ARKit)."""
    return phone.compose(calib.inverse())


def test_camera_does_not_depend_on_where_the_phone_was_calibrated_and_the_swapped_formula_does():
    rng = random.Random(7)
    wrong_caught = 0
    for _ in range(N):
        anchor, delta = random_transform(rng), random_transform(rng, reach=0.5)
        calib_a, calib_b = random_transform(rng), random_transform(rng)
        scale = rng.uniform(0.1, 10.0)
        cam_a = apply_anchor(anchor, scale, calib_a, calib_a.compose(delta))
        cam_b = apply_anchor(anchor, scale, calib_b, calib_b.compose(delta))
        assert same_pose(cam_a, cam_b)
        assert same_pose(cam_a, anchor.compose(delta.scaled_pos(scale)))
        wrong_a = anchor.compose(wrong_relative_motion(calib_a, calib_a.compose(delta)).scaled_pos(scale))
        wrong_b = anchor.compose(wrong_relative_motion(calib_b, calib_b.compose(delta)).scaled_pos(scale))
        wrong_caught += int(not same_pose(wrong_a, wrong_b, tol=1e-6))
    assert wrong_caught > 0.95 * N


def test_phone_still_at_calibration_puts_the_camera_exactly_on_the_anchor_at_any_scale():
    rng = random.Random(11)
    for _ in range(N):
        anchor, calib = random_transform(rng), random_transform(rng)
        assert same_pose(apply_anchor(anchor, rng.uniform(0.1, 10.0), calib, calib), anchor)


# --- scala: agisce sulla distanza dall'ancora, mai sulla rotazione --------------------------------------------------


def test_scale_multiplies_the_distance_from_the_anchor_and_leaves_rotation_alone():
    rng = random.Random(3)
    for _ in range(N):
        anchor, calib = random_transform(rng), random_transform(rng)
        phone = calib.compose(random_transform(rng, reach=0.5))
        k = rng.uniform(1.5, 8.0)
        one = apply_anchor(anchor, 1.0, calib, phone)
        scaled = apply_anchor(anchor, k, calib, phone)
        d_one = m3.vec_norm(m3.vec_sub(one.pos, anchor.pos))
        d_scaled = m3.vec_norm(m3.vec_sub(scaled.pos, anchor.pos))
        assert d_one > 1e-6  # il telefono si e' mosso davvero: altrimenti il rapporto non proverebbe niente
        assert abs(d_scaled / d_one - k) < 1e-9
        assert m3.quat_angle(one.quat, scaled.quat) < 1e-9
        # contrasto: la stessa posa a scala 1 NON e' quella a scala k (il parametro arriva fino al risultato)
        assert not np.allclose(one.pos, scaled.pos, atol=1e-6)


# --- matrice per Maya: riga-vettore, traslazione in 12-14 ----------------------------------------------------------


def test_maya_matrix_moves_a_local_point_as_a_row_vector_and_not_as_a_column_vector():
    rng = random.Random(5)
    wrong_caught = 0
    for _ in range(N):
        t = random_transform(rng)
        p = (rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1))
        expected_m = m3.vec_add(m3.quat_rotate(t.quat, p), t.pos)  # in metri, dalla definizione di Transform
        mat = np.array(m3.to_maya_matrix(t, unit_per_meter=100.0)).reshape(4, 4)
        p_cm = np.array([p[0] * 100.0, p[1] * 100.0, p[2] * 100.0, 1.0])
        as_row = p_cm @ mat
        as_column = mat @ p_cm
        assert np.allclose(as_row[:3], np.array(expected_m) * 100.0, atol=1e-7)
        assert abs(as_row[3] - 1.0) < 1e-12
        wrong_caught += int(not np.allclose(as_column[:3], np.array(expected_m) * 100.0, atol=1e-3))
    assert wrong_caught > 0.95 * N


@pytest.mark.parametrize("unit", [1.0, 100.0, 1000.0, 39.37007874015748])
def test_maya_matrix_roundtrip_keeps_the_pose_in_every_unit_and_the_wrong_unit_does_not(unit):
    rng = random.Random(13)
    for _ in range(50):
        t = random_transform(rng)
        assert same_pose(m3.from_maya_matrix(m3.to_maya_matrix(t, unit), unit), t)
        read_with_wrong_unit = m3.from_maya_matrix(m3.to_maya_matrix(t, unit), unit * 2.0)
        assert not np.allclose(read_with_wrong_unit.pos, t.pos, atol=1e-6)  # l'unita' conta: 2x = meta' distanza


def test_compose_then_inverse_is_identity_and_compose_is_not_commutative():
    rng = random.Random(17)
    not_commutative = 0
    for _ in range(N):
        a, b = random_transform(rng), random_transform(rng)
        assert same_pose(a.compose(b).compose(b.inverse()), a)
        assert same_pose(a.inverse().compose(a), Transform())
        not_commutative += int(not same_pose(a.compose(b), b.compose(a), tol=1e-6))
    assert not_commutative > 0.95 * N  # se a∘b == b∘a il test sopra non distinguerebbe l'ordine
