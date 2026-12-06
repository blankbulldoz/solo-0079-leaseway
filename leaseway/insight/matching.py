"""Bipartite maximum matching and order-independent classification.

The left side holds captured batch replies, the right side holds expected
exchanges.  Every left/right pair in the edge list is compatible.  A capture
and an exchange may each take part in at most one pairing.

Besides one maximum matching, this module reports alternating reachability to
classify every right vertex over *all* maximum matchings.  The classification
is a property of the graph, not of input order or of the particular maximum
matching found first:

* a right vertex with no edge is ``no_evidence``,
* a right vertex matched by every maximum matching is ``confirmed``,
* every other right vertex with an edge is only ``possible``.

A matched right vertex can be swapped out of the matching exactly when it is
reachable from an unmatched right vertex by an alternating path: take an
unmatched edge into a left vertex, then that left vertex's matched edge into
another right vertex, and continue.  Right vertices outside that reachable
set are matched by every maximum matching.
"""

from collections import deque


def _hopcroft_karp(adjacency, right_count):
    left_count = len(adjacency)
    pair_left = [-1] * left_count
    pair_right = [-1] * right_count
    distance = [-1] * left_count

    def layers():
        queue = deque()
        found = False
        for left in range(left_count):
            if pair_left[left] == -1:
                distance[left] = 0
                queue.append(left)
            else:
                distance[left] = -1
        while queue:
            left = queue.popleft()
            for right in adjacency[left]:
                partner = pair_right[right]
                if partner == -1:
                    found = True
                elif distance[partner] == -1:
                    distance[partner] = distance[left] + 1
                    queue.append(partner)
        return found

    def augment(root):
        # Iterative layered depth-first search.  Each frame holds a left
        # vertex, its next edge position, and the right edge taken to reach
        # the next frame.  Augmenting rewrites the whole root path.
        stack = [[root, 0]]
        chosen = []
        while stack:
            left, index = stack[-1]
            while index < len(adjacency[left]):
                right = adjacency[left][index]
                stack[-1][1] = index = index + 1
                partner = pair_right[right]
                if partner == -1:
                    lefts = [frame[0] for frame in stack]
                    rights = chosen + [right]
                    for item, edge in zip(lefts, rights, strict=True):
                        pair_left[item] = edge
                        pair_right[edge] = item
                    return True
                if distance[partner] == distance[left] + 1:
                    chosen.append(right)
                    stack.append([partner, 0])
                    break
            else:
                stack.pop()
                if chosen:
                    chosen.pop()
                distance[left] = -1
        return False

    while layers():
        for left in range(left_count):
            if pair_left[left] == -1:
                augment(left)
    return pair_left, pair_right


def analyse(adjacency, right_count):
    """Return one maximum matching plus reachability from free right vertices.

    ``reachable_right`` includes every free right vertex and every matched
    right vertex that an alternating path from a free right vertex can reach.
    Matched right vertices outside it appear in every maximum matching.
    """
    pair_left, pair_right = _hopcroft_karp(adjacency, right_count)
    reverse = [[] for _ in range(right_count)]
    for left, edges in enumerate(adjacency):
        for right in edges:
            reverse[right].append(left)

    reachable_right = {right for right in range(right_count) if pair_right[right] == -1}
    queue = list(reachable_right)
    while queue:
        right = queue.pop()
        for left in reverse[right]:
            if pair_left[left] == right:
                continue
            partner = pair_left[left]
            if partner != -1 and partner not in reachable_right:
                reachable_right.add(partner)
                queue.append(partner)

    # Left vertices reachable from an unmatched left vertex by an alternating
    # path can be dropped from some maximum matching; the rest are matched by
    # every maximum matching.
    reachable_left = {left for left in range(len(adjacency)) if pair_left[left] == -1}
    queue = list(reachable_left)
    while queue:
        left = queue.pop()
        for right in adjacency[left]:
            if pair_left[left] == right:
                continue
            partner = pair_right[right]
            if partner != -1 and partner not in reachable_left:
                reachable_left.add(partner)
                queue.append(partner)

    present_right = {right for right in range(right_count) if reverse[right]}
    essential_right = {right for right in present_right
                       if pair_right[right] != -1 and right not in reachable_right}
    essential_left = {left for left in range(len(adjacency))
                      if pair_left[left] != -1 and left not in reachable_left}
    stranded_left = {left for left in range(len(adjacency))
                     if pair_left[left] == -1 and adjacency[left]}
    return {
        'pair_left': pair_left,
        'pair_right': pair_right,
        'reachable_right': reachable_right,
        'reachable_left': reachable_left,
        'present_right': present_right,
        'essential_right': essential_right,
        'essential_left': essential_left,
        'stranded_left': stranded_left,
        'degrees': [len(edges) for edges in adjacency],
        'matched': sum(1 for right in range(right_count) if pair_right[right] != -1),
        'captures': sum(1 for left in range(len(adjacency)) if pair_left[left] != -1),
    }


def right_state(result, right):
    """Return ``no_evidence``, ``confirmed`` or ``possible`` for a right vertex."""
    if right not in result['present_right']:
        return 'no_evidence'
    if right in result['essential_right']:
        return 'confirmed'
    return 'possible'


def left_state(result, left):
    """Return an order-independent status for a capture (left vertex).

    ``unpaired`` means the capture is compatible with no exchange at all.
    ``certain`` means every maximum pairing uses this capture.  ``tentative``
    means it has plausible exchanges but some maximum pairing leaves it
    unused, or its partner can be swapped, so a single chosen matching must
    not be reported as the answer.
    """
    if not result['degrees'][left]:
        return 'unpaired'
    if left in result['essential_left']:
        return 'certain'
    return 'tentative'
