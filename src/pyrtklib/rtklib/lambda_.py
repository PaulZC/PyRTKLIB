"""
Integer ambiguity estimation (LAMBDA/MLAMBDA)

Python port of lambda.c (rtklibexplorer RTKLIB 2.5.1): integer ambiguity
estimation by LAMBDA reduction and MLAMBDA search. (The module is named
``lambda_`` because "lambda" is a Python keyword.)

Copyright (C) 2007-2020 T.Takasu, rtklibexplorer contributors (BSD-2-Clause).
Python port for PyRTKLIB.
"""

import math
import sys

from pyrtklib.rtklib.rtkcmn import eye, mat, matmul, solve, zeros

LOOPMAX = 10000


def ROUND(x: float) -> float:
    """
    Round to the nearest integer (halves up).

    :param float x: input value
    :return: rounded value
    :rtype: float
    """
    return math.floor(x + 0.5)


def SGN(x: float) -> float:
    """
    Sign of a value.

    :param float x: value
    :return: -1.0 if x is not positive, otherwise 1.0
    :rtype: float
    """
    return -1.0 if x <= 0.0 else 1.0


def LD(n: int, Q, L, D) -> int:
    """
    LD factorization (``Q=L'*diag(D)*L``).

    :param int n: number of items
    :param list Q: covariance matrix
    :param list L: lower triangular matrix (column-major)
    :param list D: diagonal matrix, as a vector
    :return: status (0: ok, -1: error)
    :rtype: int
    """
    info = 0
    A = list(Q[: n * n])
    for i in range(n - 1, -1, -1):
        D[i] = A[i + i * n]
        if D[i] <= 0.0:
            info = -1
            break
        a = math.sqrt(D[i])
        for j in range(i + 1):
            L[i + j * n] = A[i + j * n] / a
        for j in range(i):
            lij = L[i + j * n]
            for k in range(j + 1):
                A[j + k * n] -= L[i + k * n] * lij
        lii = L[i + i * n]
        for j in range(i + 1):
            L[i + j * n] /= lii
    if info:
        sys.stderr.write("lambda.c : LD factorization error\n")
    return info


def gauss(n: int, L, Z, i: int, j: int):
    """
    Integer gauss transformation.

    :param int n: number of items
    :param list L: lower triangular matrix (column-major)
    :param list Z: transformation matrix (column-major)
    :param int i: row index
    :param int j: column index
    """
    mu = int(ROUND(L[i + j * n]))
    if mu != 0:
        for k in range(i, n):
            L[k + n * j] -= float(mu) * L[k + i * n]
        for k in range(n):
            Z[k + n * j] -= float(mu) * Z[k + i * n]


def perm(n: int, L, D, j: int, del_: float, Z):
    """
    Permutations.

    :param int n: number of items
    :param list L: lower triangular matrix (column-major)
    :param list D: diagonal matrix, as a vector
    :param int j: index of the first element to exchange
    :param float del_: new diagonal element
    :param list Z: transformation matrix (column-major)
    """
    eta = D[j] / del_
    lam = D[j + 1] * L[j + 1 + j * n] / del_
    D[j] = eta * D[j + 1]
    D[j + 1] = del_
    for k in range(j):
        a0 = L[j + k * n]
        a1 = L[j + 1 + k * n]
        L[j + k * n] = -L[j + 1 + j * n] * a0 + a1
        L[j + 1 + k * n] = eta * a0 + lam * a1
    L[j + 1 + j * n] = lam
    for k in range(j + 2, n):
        L[k + j * n], L[k + (j + 1) * n] = L[k + (j + 1) * n], L[k + j * n]
    for k in range(n):
        Z[k + j * n], Z[k + (j + 1) * n] = Z[k + (j + 1) * n], Z[k + j * n]


def reduction(n: int, L, D, Z):
    """
    Lambda reduction (``z=Z'*a, Qz=Z'*Q*Z=L'*diag(D)*L``) (ref.[1]).

    :param int n: number of items
    :param list L: lower triangular matrix (column-major)
    :param list D: diagonal matrix, as a vector
    :param list Z: transformation matrix (column-major)
    """
    j = n - 2
    k = n - 2
    while j >= 0:
        if j <= k:
            for i in range(j + 1, n):
                gauss(n, L, Z, i, j)
        del_ = D[j] + L[j + 1 + j * n] * L[j + 1 + j * n] * D[j + 1]
        if del_ + 1e-6 < D[j + 1]:
            perm(n, L, D, j, del_, Z)
            k = j
            j = n - 2
        else:
            j -= 1


def search(n: int, m: int, L, D, zs, zn, s) -> int:
    """
    Modified LAMBDA (MLAMBDA) search.

    :param int n: number of ambiguities
    :param int m: number of fixed solutions
    :param list L: lower triangular matrix (column-major)
    :param list D: diagonal matrix, as a vector
    :param list zs: real-valued ambiguities
    :param list zn: integer candidates (n x m), output
    :param list s: sums of squared residuals, output
    :return: status (0: ok, -2: search loop count overflow)
    :rtype: int
    """
    nn = 0
    imax = 0
    maxdist = 1e99
    S = zeros(n, n)
    dist = mat(n, 1)
    zb = mat(n, 1)
    z = mat(n, 1)
    step = mat(n, 1)
    k = n - 1
    dist[k] = 0.0
    zb[k] = zs[k]
    z[k] = ROUND(zb[k])
    y = zb[k] - z[k]
    step[k] = SGN(y)
    c = 0
    while c < LOOPMAX:
        newdist = dist[k] + y * y / D[k]
        if newdist < maxdist:
            if k != 0:
                k -= 1
                dist[k] = newdist
                dz = z[k + 1] - zb[k + 1]
                for i in range(k + 1):
                    S[k + i * n] = S[k + 1 + i * n] + dz * L[k + 1 + i * n]
                zb[k] = zs[k] + S[k + k * n]
                z[k] = ROUND(zb[k])
                y = zb[k] - z[k]
                step[k] = SGN(y)
            else:
                if nn < m:
                    if nn == 0 or newdist > s[imax]:
                        imax = nn
                    for i in range(n):
                        zn[i + nn * n] = z[i]
                    s[nn] = newdist
                    nn += 1
                else:
                    if newdist < s[imax]:
                        for i in range(n):
                            zn[i + imax * n] = z[i]
                        s[imax] = newdist
                        imax = 0
                        for i in range(m):
                            if s[imax] < s[i]:
                                imax = i
                    maxdist = s[imax]
                z[0] += step[0]
                y = zb[0] - z[0]
                step[0] = -step[0] - SGN(step[0])
        else:
            if k == n - 1:
                break
            k += 1
            z[k] += step[k]
            y = zb[k] - z[k]
            step[k] = -step[k] - SGN(step[k])
        c += 1
    for i in range(m - 1):
        for j in range(i + 1, m):
            if s[i] < s[j]:
                continue
            s[i], s[j] = s[j], s[i]
            for k in range(n):
                zn[k + i * n], zn[k + j * n] = zn[k + j * n], zn[k + i * n]
    if c >= LOOPMAX:
        sys.stderr.write("lambda.c : search loop count overflow\n")
        return -2
    return 0


def lambda_(n: int, m: int, a, Q, F, s) -> int:
    """
    lambda/MLAMBDA integer least-square estimation.

    :param int n: number of float parameters
    :param int m: number of fixed solutions
    :param list a: float parameters (n x 1) (double-diff phase biases)
    :param list Q: covariance matrix of float parameters (n x n)
    :param list F: fixed solutions (n x m), output
    :param list s: sums of squared residuals of the fixed solutions (1 x m), output
    :return: status (0: ok,other:error)
    :rtype: int
    """
    if n <= 0 or m <= 0:
        return -1
    L = zeros(n, n)
    D = mat(n, 1)
    Z = eye(n)
    z = mat(n, 1)
    E = mat(n, m)
    info = LD(n, Q, L, D)
    if not info:
        reduction(n, L, D, Z)
        matmul("TN", n, 1, n, Z, a, z)
        info = search(n, m, L, D, z, E, s)
        if not info:
            info = solve("T", Z, E, n, m, F)
    return info


def lambda_reduction(n: int, Q, Z) -> int:
    """
    LAMBDA reduction.

    :param int n: number of float parameters
    :param list Q: covariance matrix of float parameters (n x n)
    :param list Z: LAMBDA reduction matrix (n x n), output
    :return: status (0: ok,other:error)
    :rtype: int
    """
    if n <= 0:
        return -1
    L = zeros(n, n)
    D = mat(n, 1)
    for i in range(n):
        for j in range(n):
            Z[i + j * n] = 1.0 if i == j else 0.0
    info = LD(n, Q, L, D)
    if info:
        return info
    reduction(n, L, D, Z)
    return 0


def lambda_search(n: int, m: int, a, Q, F, s) -> int:
    """
    MLAMBDA search.

    :param int n: number of float parameters
    :param int m: number of fixed solutions
    :param list a: float parameters (n x 1)
    :param list Q: covariance matrix of float parameters (n x n)
    :param list F: fixed solutions (n x m), output
    :param list s: sums of squared residuals of the fixed solutions (1 x m), output
    :return: status (0: ok,other:error)
    :rtype: int
    """
    if n <= 0 or m <= 0:
        return -1
    L = zeros(n, n)
    D = mat(n, 1)
    info = LD(n, Q, L, D)
    if info:
        return info
    return search(n, m, L, D, a, F, s)
