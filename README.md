# Live Median Scoreboard

A real-time scoreboard that dynamically calculates the **running median of incoming scores** using a manually implemented Two-Heap data structure.

The project demonstrates efficient stream processing and Data Structures & Algorithms by maintaining the median without repeatedly sorting the entire dataset.

## Key Features

- **Live Median Calculation:** Updates the median whenever a new score is inserted.
- **Two-Heap Algorithm:** Uses a Max Heap and Min Heap to maintain the lower and upper halves of the dataset.
- **Manual Heap Implementation:** Implements heap operations from scratch without using Python's `heapq`.
- **Efficient Insertion:** Processes each score in O(log n) time.
- **Constant-Time Median Lookup:** Retrieves the current median in O(1) time.
- **Input Validation:** Accepts only signed 32-bit integers and rejects invalid inputs.
- **Score History:** Maintains historical insertion records with pagination support.
- **Chart Optimization:** Samples large datasets to keep visualizations responsive.
- **Clear All:** Resets the scoreboard and its internal state.

## How It Works

The core engine uses two heaps:

### 1. Lower Half — Max Heap
- Stores the smaller half of all scores.
- Implemented using a Min Heap with negated values.
- The root represents the maximum element of the lower half.

### 2. Upper Half — Min Heap
- Stores the larger half of all scores.
- Stores original score values.
- The root represents the minimum element of the upper half.

### Heap Invariants

The algorithm maintains two conditions after every insertion:

1. Every element in the lower half is less than or equal to every element in the upper half.
2. The size difference between the two heaps never exceeds one.

The median is calculated directly from the heap roots, eliminating the need for repeated sorting.

## Algorithm Workflow

1. Receive a new score.
2. Validate its type and 32-bit signed integer range.
3. Insert it into the appropriate heap.
4. Rebalance the heaps if their sizes differ by more than one.
5. Calculate the running median from the heap roots.
6. Update score statistics and insertion history.
7. Return the updated result.

## Complexity Analysis

| Operation | Time Complexity |
|---|---|
| Heap Insertion | O(log n) |
| Heap Removal | O(log n) |
| Sift Up | O(log n) |
| Sift Down | O(log n) |
| Add Score | O(log n) |
| Get Median | O(1) |
| Get Statistics | O(1) |
| Get History | O(k) |
| Clear | O(n) |

**Auxiliary Space Complexity:** O(n), including the two heaps and stored history.

## Core Implementation

The standalone median engine is implemented in:

`median_engine.py`

| Function / Method | Responsibility |
|---|---|
| `sift_up()` | Restores min-heap ordering upwards |
| `sift_down()` | Restores min-heap ordering downwards |
| `heap_push()` | Inserts an element into a heap |
| `heap_pop()` | Removes the root element |
| `validate_int32()` | Validates incoming scores |
| `add_score()` | Handles insertion and rebalancing |
| `get_median()` | Calculates the current median |
| `get_stats()` | Returns scoreboard statistics |
| `get_history()` | Retrieves historical records |
| `get_chart_series()` | Generates optimized chart data |
| `clear()` | Resets the entire engine |

## Input Constraints

- Only Python integers are accepted.
- Boolean values are explicitly rejected.
- Minimum value: `-2147483648`
- Maximum value: `2147483647`

## Technologies & Concepts

- **Language:** Python
- **Core DSA:** Binary Heaps, Max Heap, Min Heap
- **Algorithms:** Two-Heap Running Median, Heap Rebalancing
- **Concepts:** Stream Processing, Time Complexity, Space Complexity, Input Validation

## Why Two Heaps?

A conventional approach would require sorting all previously received scores after every insertion, resulting in O(n log n) sorting time per update.

The Two-Heap approach reduces insertion time to O(log n) and median retrieval to O(1), making it suitable for continuously arriving data.

## Project Objective

The objective is to demonstrate how carefully designed data structures can optimize real-time data processing, particularly when frequently querying the median of a continuously growing stream of numerical values.
