"""
median_engine.py

Standalone Two-Heap Median Maintenance Engine.
Maintains the running median of a stream of 32-bit signed integers in:
  - O(log n) time per insertion
  - O(1) time per median lookup
  - O(n) auxiliary space

Completely independent of Flask or any web/UI layer.
Uses manual array-backed binary heap operations (no heapq, sorted, .sort,
statistics, NumPy, or Pandas).
"""

INT32_MIN = -2147483648
INT32_MAX = 2147483647


def sift_up(heap, index):
    """
    Restore the min-heap invariant by moving the element at `index` upward
    toward the root until its parent is smaller than or equal to it.
    """
    while index > 0:
        parent_index = (index - 1) // 2
        if heap[index] < heap[parent_index]:
            # Swap child with larger parent to maintain min-heap ordering.
            temp = heap[index]
            heap[index] = heap[parent_index]
            heap[parent_index] = temp
            index = parent_index
        else:
            break


def sift_down(heap, index, size):
    """
    Restore the min-heap invariant by moving the element at `index` downward
    toward the leaves until both children are greater than or equal to it.
    """
    while True:
        left_child = 2 * index + 1
        right_child = 2 * index + 2
        smallest = index

        if left_child < size and heap[left_child] < heap[smallest]:
            smallest = left_child

        if right_child < size and heap[right_child] < heap[smallest]:
            smallest = right_child

        if smallest == index:
            break

        # Swap current node with its smaller child and continue sifting down.
        temp = heap[index]
        heap[index] = heap[smallest]
        heap[smallest] = temp
        index = smallest


def heap_push(heap, value, current_size):
    """
    Insert `value` into the min-heap list and sift it up to its valid position.
    Returns the updated heap size.
    """
    heap.append(value)
    new_size = current_size + 1
    sift_up(heap, new_size - 1)
    return new_size


def heap_pop(heap, current_size):
    """
    Remove and return the minimum element (root) from the min-heap list,
    then restore heap ordering via sift_down.
    """
    if current_size <= 0:
        raise IndexError("Cannot pop from an empty heap.")

    root_value = heap[0]
    last_value = heap.pop()
    new_size = current_size - 1

    if new_size > 0:
        heap[0] = last_value
        sift_down(heap, 0, new_size)

    return root_value, new_size


def validate_int32(score):
    """
    Validate that `score` is a genuine Python int (excluding booleans)
    within the 32-bit signed integer range [-2147483648, 2147483647].
    """
    if isinstance(score, bool) or not isinstance(score, int):
        raise TypeError("Score must be a signed integer.")
    if score < INT32_MIN or score > INT32_MAX:
        raise ValueError(
            "Score must be within 32-bit signed integer range [-2147483648, 2147483647]."
        )
    return score


class MedianEngine:
    """
    Two-Heap running median data structure.

    - `lower_half`: Max Heap (simulated via negated integers in a min-heap)
      storing the smaller half of all inserted scores.
    - `upper_half`: Min Heap storing the larger half of all inserted scores.

    Invariants preserved after every insertion:
      1. Every score in `lower_half` <= every score in `upper_half`.
      2. |lower_size - upper_size| <= 1.
    """

    def __init__(self):
        self.lower_half = []
        self.upper_half = []
        self.lower_size = 0
        self.upper_size = 0
        self.total_scores = 0
        self.latest_score = None
        self.current_median = None
        # Stored as compact tuples: (insertion_number, score, running_median)
        self._history = []

    def add_score(self, score, record_history=True):
        """
        Insert one 32-bit signed integer score in O(log n) time and
        update the running median in O(1) time.
        """
        validate_int32(score)

        # Step 1: Route score to the appropriate half.
        # Note: lower_half stores negated values so -lower_half[0] is the max of lower_half.
        if self.lower_size == 0 or score <= -self.lower_half[0]:
            self.lower_size = heap_push(self.lower_half, -score, self.lower_size)
        else:
            self.upper_size = heap_push(self.upper_half, score, self.upper_size)

        # Step 2: Rebalance heaps so size difference never exceeds 1.
        if self.lower_size > self.upper_size + 1:
            moved_value, self.lower_size = heap_pop(self.lower_half, self.lower_size)
            self.upper_size = heap_push(self.upper_half, -moved_value, self.upper_size)
        elif self.upper_size > self.lower_size + 1:
            moved_value, self.upper_size = heap_pop(self.upper_half, self.upper_size)
            self.lower_size = heap_push(self.lower_half, -moved_value, self.lower_size)

        # Step 3: Update metadata and compute median in O(1).
        self.total_scores += 1
        self.latest_score = score
        self.current_median = self.get_median()

        if record_history:
            self._history.append((self.total_scores, score, self.current_median))

        return {
            "insertion": self.total_scores,
            "score": score,
            "median": self.current_median,
            "lower_size": self.lower_size,
            "upper_size": self.upper_size,
        }

    def get_median(self):
        """
        Return the current median in O(1) time without modifying either heap.
        Returns None when no scores have been inserted.
        """
        if self.total_scores == 0:
            return None

        if self.lower_size > self.upper_size:
            return -self.lower_half[0]

        if self.upper_size > self.lower_size:
            return self.upper_half[0]

        # Even total count: average the two middle values.
        left_middle = -self.lower_half[0]
        right_middle = self.upper_half[0]
        middle_sum = left_middle + right_middle
        if middle_sum % 2 == 0:
            return middle_sum // 2
        return middle_sum / 2

    def get_stats(self):
        """Return a snapshot of all live scoreboard statistics."""
        lower_peak = -self.lower_half[0] if self.lower_size > 0 else None
        upper_peak = self.upper_half[0] if self.upper_size > 0 else None
        return {
            "total_scores": self.total_scores,
            "latest_score": self.latest_score,
            "current_median": self.current_median,
            "lower_heap_size": self.lower_size,
            "upper_heap_size": self.upper_size,
            "lower_heap_top": lower_peak,
            "upper_heap_top": upper_peak,
        }

    def get_history(self, offset=0, limit=None):
        """
        Return score insertion history as a list of dictionaries.
        Supports optional slicing for paginated views of large streams.
        """
        if offset < 0:
            offset = 0
        if limit is None:
            entries = self._history[offset:]
        else:
            entries = self._history[offset : offset + limit]

        return [
            {"insertion": item[0], "score": item[1], "median": item[2]}
            for item in entries
        ]

    def get_chart_series(self, max_points=1200):
        """
        Return (insertion, median) points for visualization.
        When history is within `max_points`, returns every single point.
        For huge datasets (e.g., 100,000 scores), samples evenly while always
        preserving the first and latest points so the chart stays responsive.
        """
        count = self.total_scores
        if count == 0:
            return []

        if count <= max_points:
            return [{"x": item[0], "y": item[2], "score": item[1]} for item in self._history]

        series = []
        step = (count - 1) / (max_points - 1)
        last_idx = -1
        i = 0
        while i < max_points:
            idx = int(i * step)
            if idx >= count:
                idx = count - 1
            if idx != last_idx:
                item = self._history[idx]
                series.append({"x": item[0], "y": item[2], "score": item[1]})
                last_idx = idx
            i += 1

        # Guarantee the latest insertion point is always included.
        if last_idx != count - 1:
            item = self._history[count - 1]
            series.append({"x": item[0], "y": item[2], "score": item[1]})

        return series

    def clear(self):
        """Reset both heaps and all tracked statistics to initial state."""
        self.lower_half = []
        self.upper_half = []
        self.lower_size = 0
        self.upper_size = 0
        self.total_scores = 0
        self.latest_score = None
        self.current_median = None
        self._history = []
