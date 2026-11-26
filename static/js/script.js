/**
 * script.js
 *
 * Frontend UI controller for the Live Median Scoreboard.
 * All core algorithmic logic (Two-Heap maintenance, median calculation,
 * file parsing, and benchmarking) executes strictly in the Python Flask backend.
 * This script handles Fetch API calls, Replay timers, Chart.js rendering, and DOM updates.
 */

(() => {
    "use strict";

    const INT32_MIN = -2147483648;
    const INT32_MAX = 2147483647;

    // Speed profiles for sequential replay: { intervalMs, batchSize }
    const SPEED_PROFILES = {
        "0.5x": { intervalMs: 1200, batchSize: 1 },
        "1x": { intervalMs: 500, batchSize: 1 },
        "2x": { intervalMs: 250, batchSize: 1 },
        "5x": { intervalMs: 100, batchSize: 1 },
        "25x": { intervalMs: 80, batchSize: 10 },
        "200x": { intervalMs: 50, batchSize: 250 },
        "turbo": { intervalMs: 30, batchSize: 2500 },
    };

    // DOM Elements
    const elTotalScores = document.getElementById("stat-total-scores");
    const elCurrentMedian = document.getElementById("stat-current-median");
    const elMedianNote = document.getElementById("stat-median-note");
    const elLatestScore = document.getElementById("stat-latest-score");
    const elLowerSize = document.getElementById("stat-lower-size");
    const elUpperSize = document.getElementById("stat-upper-size");
    const elBalanceLowerBar = document.getElementById("balance-bar-lower");
    const elHeapPeaks = document.getElementById("stat-heap-peaks");

    const elAlgoLowerSize = document.getElementById("algo-lower-size");
    const elAlgoUpperSize = document.getElementById("algo-upper-size");
    const elAlgoLowerTop = document.getElementById("algo-lower-top");
    const elAlgoUpperTop = document.getElementById("algo-upper-top");

    const elScoreForm = document.getElementById("add-score-form");
    const elScoreInput = document.getElementById("score-input");
    const elFeedback = document.getElementById("input-feedback");
    const elQuickChips = document.querySelectorAll("[data-quick-score]");

    const elClearBtn = document.getElementById("clear-all-btn");
    const elClearModal = document.getElementById("clear-modal");
    const elCancelClearBtn = document.getElementById("cancel-clear-btn");
    const elConfirmClearBtn = document.getElementById("confirm-clear-btn");

    const elReplayFileInput = document.getElementById("replay-file-input");
    const elDropzone = document.getElementById("file-dropzone");
    const elSelectedFileLabel = document.getElementById("selected-file-label");
    const elStartFileReplayBtn = document.getElementById("start-file-replay-btn");
    const elSampleReplayBtn = document.getElementById("sample-replay-btn");
    const elSpeedSelect = document.getElementById("replay-speed-select");
    const elPauseBtn = document.getElementById("replay-pause-btn");
    const elResumeBtn = document.getElementById("replay-resume-btn");
    const elStopBtn = document.getElementById("replay-stop-btn");
    const elProgressLabel = document.getElementById("replay-progress-label");
    const elProgressPct = document.getElementById("replay-progress-pct");
    const elProgressFill = document.getElementById("replay-progress-fill");
    const elStatusPill = document.getElementById("replay-status-pill");
    const elStatusText = document.getElementById("replay-status-text");

    const elChartBadge = document.getElementById("chart-points-badge");
    const elHistoryBody = document.getElementById("history-table-body");
    const elHistoryOrderBtn = document.getElementById("history-order-btn");
    const elPrevPageBtn = document.getElementById("prev-page-btn");
    const elNextPageBtn = document.getElementById("next-page-btn");
    const elPageIndicator = document.getElementById("page-indicator");

    const elBenchSize = document.getElementById("benchmark-size-select");
    const elRunBenchBtn = document.getElementById("run-benchmark-btn");
    const elBenchHeapTime = document.getElementById("bench-heap-time");
    const elBenchSortTime = document.getElementById("bench-sort-time");
    const elBenchTotalScores = document.getElementById("bench-total-scores");
    const elBenchBanner = document.getElementById("bench-summary-banner");

    // Application UI State (visualization & playback timers only)
    const state = {
        historyPage: 1,
        perPage: 100,
        totalPages: 1,
        order: "desc",
        selectedFile: null,
        replayTimer: null,
        replayStatus: "idle", // idle | playing | paused
        replayInFlight: false,
        clearEpoch: 0,
        lastInsertedIndex: 0,
    };

    let medianChart = null;

    // Formatting Helpers
    function formatNumber(num) {
        if (num === null || num === undefined) return "—";
        return Number(num).toLocaleString("en-US");
    }

    function formatMedian(val) {
        if (val === null || val === undefined) return "—";
        if (Number.isInteger(val)) return Number(val).toLocaleString("en-US");
        return Number(val).toLocaleString("en-US", {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
        });
    }

    function showFeedback(message, type = "error") {
        elFeedback.textContent = message;
        elFeedback.className = `feedback-msg ${type === "success" ? "feedback-success" : "feedback-error"}`;
    }

    function clearFeedback() {
        elFeedback.textContent = "";
        elFeedback.className = "feedback-msg";
    }

    // Chart.js Initialization
    function initChart() {
        const canvas = document.getElementById("median-chart");
        if (!canvas || typeof Chart === "undefined") return;

        const ctx = canvas.getContext("2d");
        const gradient = ctx.createLinearGradient(0, 0, 0, 340);
        gradient.addColorStop(0, "rgba(168, 85, 247, 0.38)");
        gradient.addColorStop(1, "rgba(139, 92, 246, 0.0)");

        medianChart = new Chart(ctx, {
            type: "line",
            data: {
                datasets: [
                    {
                        label: "Running Median",
                        data: [],
                        borderColor: "#a855f7",
                        backgroundColor: gradient,
                        borderWidth: 2.4,
                        fill: true,
                        tension: 0.18,
                        pointRadius: 3,
                        pointHoverRadius: 6,
                        pointBackgroundColor: "#ddd6fe",
                        pointBorderColor: "#7c3aed",
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                parsing: false,
                animation: { duration: 180 },
                interaction: {
                    mode: "nearest",
                    axis: "x",
                    intersect: false,
                },
                plugins: {
                    legend: {
                        display: false,
                    },
                    tooltip: {
                        backgroundColor: "rgba(12, 13, 22, 0.95)",
                        borderColor: "rgba(168, 85, 247, 0.55)",
                        borderWidth: 1,
                        titleColor: "#e9d5ff",
                        bodyColor: "#f5f3ff",
                        padding: 10,
                        callbacks: {
                            title: (items) => {
                                if (!items.length) return "";
                                return `Insertion #${formatNumber(items[0].raw.x)}`;
                            },
                            label: (item) => {
                                const raw = item.raw;
                                return [
                                    `Running Median: ${formatMedian(raw.y)}`,
                                    `Score Entered: ${formatNumber(raw.score)}`,
                                ];
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        type: "linear",
                        title: {
                            display: true,
                            text: "Number of Inserted Scores",
                            color: "#a5a3bd",
                            font: { size: 12, weight: "600" },
                        },
                        ticks: {
                            color: "#8f8da8",
                            precision: 0,
                        },
                        grid: {
                            color: "rgba(255, 255, 255, 0.05)",
                        },
                    },
                    y: {
                        title: {
                            display: true,
                            text: "Running Median",
                            color: "#a5a3bd",
                            font: { size: 12, weight: "600" },
                        },
                        ticks: {
                            color: "#8f8da8",
                        },
                        grid: {
                            color: "rgba(255, 255, 255, 0.05)",
                        },
                    },
                },
            },
        });
    }

    function updateChart(series, totalScores) {
        if (!medianChart) return;
        const points = Array.isArray(series) ? series : [];
        const dataset = medianChart.data.datasets[0];
        dataset.data = points;
        // Hide point dots when curve is dense so large replays render cleanly
        dataset.pointRadius = points.length > 120 ? 0 : 3.2;
        elChartBadge.textContent = `${formatNumber(totalScores)} pts`;
        medianChart.update(points.length > 250 || state.replayStatus === "playing" ? "none" : "active");
    }

    // Statistics Rendering
    function updateStatsUI(stats) {
        if (!stats) return;
        const total = stats.total_scores || 0;
        const lower = stats.lower_heap_size || 0;
        const upper = stats.upper_heap_size || 0;

        elTotalScores.textContent = formatNumber(total);
        elCurrentMedian.textContent = formatMedian(stats.current_median);
        elLatestScore.textContent = formatNumber(stats.latest_score);
        elLowerSize.textContent = formatNumber(lower);
        elUpperSize.textContent = formatNumber(upper);

        elAlgoLowerSize.textContent = formatNumber(lower);
        elAlgoUpperSize.textContent = formatNumber(upper);
        elAlgoLowerTop.textContent = formatNumber(stats.lower_heap_top);
        elAlgoUpperTop.textContent = formatNumber(stats.upper_heap_top);

        elHeapPeaks.textContent = `Max(L): ${formatNumber(stats.lower_heap_top)} • Min(U): ${formatNumber(stats.upper_heap_top)}`;

        if (total === 0) {
            elMedianNote.textContent = "Awaiting first score";
            elBalanceLowerBar.style.width = "50%";
        } else {
            elMedianNote.textContent =
                total % 2 === 0
                    ? "Mean of two middle heap roots"
                    : "Exact root of larger heap";
            const lowerPct = (lower / total) * 100;
            elBalanceLowerBar.style.width = `${lowerPct.toFixed(1)}%`;
        }
    }

    // History Table Fetching & Rendering
    async function fetchAndRenderHistory(includeChart = false) {
        const params = new URLSearchParams({
            page: String(state.historyPage),
            per_page: String(state.perPage),
            order: state.order,
            include_chart: includeChart ? "1" : "0",
        });

        try {
            const res = await fetch(`/api/history?${params.toString()}`);
            if (!res.ok) return;
            const data = await res.json();

            state.totalPages = data.total_pages || 1;
            if (state.historyPage > state.totalPages) {
                state.historyPage = state.totalPages;
            }

            renderHistoryTable(data.history || []);
            updatePaginationUI(data.total || 0);

            if (includeChart && Array.isArray(data.chart_series)) {
                updateChart(data.chart_series, data.total || 0);
            }
        } catch (err) {
            console.error("Failed to fetch history:", err);
        }
    }

    function renderHistoryTable(rows) {
        if (!rows.length) {
            elHistoryBody.innerHTML = `
                <tr class="empty-row">
                    <td colspan="3">No scores recorded yet. Add a score or run a replay.</td>
                </tr>`;
            return;
        }

        const fragment = document.createDocumentFragment();
        for (const row of rows) {
            const tr = document.createElement("tr");
            if (row.insertion > state.lastInsertedIndex) {
                tr.classList.add("row-new");
            }

            const tdIdx = document.createElement("td");
            tdIdx.textContent = `#${formatNumber(row.insertion)}`;

            const tdScore = document.createElement("td");
            tdScore.textContent = formatNumber(row.score);

            const tdMed = document.createElement("td");
            tdMed.className = "median-cell";
            tdMed.textContent = formatMedian(row.median);

            tr.append(tdIdx, tdScore, tdMed);
            fragment.appendChild(tr);
        }

        elHistoryBody.innerHTML = "";
        elHistoryBody.appendChild(fragment);

        const maxInsertion = rows.reduce((acc, r) => Math.max(acc, r.insertion), 0);
        if (maxInsertion > state.lastInsertedIndex) {
            state.lastInsertedIndex = maxInsertion;
        }
    }

    function updatePaginationUI(total) {
        elPageIndicator.textContent = `Page ${state.historyPage} / ${state.totalPages} (${formatNumber(total)} rows)`;
        elPrevPageBtn.disabled = state.historyPage <= 1;
        elNextPageBtn.disabled = state.historyPage >= state.totalPages;
    }

    // Add Single Score
    async function submitScore(rawText) {
        const trimmed = String(rawText).trim();
        if (!trimmed) {
            showFeedback("Please enter a 32-bit signed integer score.");
            return;
        }

        if (!/^[+-]?\d+$/.test(trimmed)) {
            showFeedback("Invalid input: only whole signed integers (e.g., -42, 0, 100) are allowed.");
            return;
        }

        const num = Number(trimmed);
        if (!Number.isSafeInteger(num) || num < INT32_MIN || num > INT32_MAX) {
            showFeedback("Out of range: score must be between -2,147,483,648 and 2,147,483,647.");
            return;
        }

        clearFeedback();
        try {
            const res = await fetch("/api/add-score", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ score: num }),
            });
            const data = await res.json();
            if (!res.ok) {
                showFeedback(data.error || "Failed to add score.");
                return;
            }

            updateStatsUI(data.stats);
            updateChart(data.chart_series, data.stats.total_scores);
            if (state.order === "desc") {
                state.historyPage = 1;
            }
            await fetchAndRenderHistory(false);

            elScoreInput.value = "";
            elScoreInput.focus();
            showFeedback(
                `Inserted ${formatNumber(data.step.score)} → Running median: ${formatMedian(data.step.median)}`,
                "success"
            );
        } catch (err) {
            showFeedback("Network error while communicating with Flask backend.");
        }
    }

    // Replay Controls & Playback Loop
    function setReplayUIState(status, replayInfo = null) {
        state.replayStatus = status;

        elStatusPill.classList.remove("status-idle", "status-playing", "status-paused");
        if (status === "playing") {
            elStatusPill.classList.add("status-playing");
            elStatusText.textContent = "REPLAYING";
            elPauseBtn.disabled = false;
            elResumeBtn.disabled = true;
            elStopBtn.disabled = false;
        } else if (status === "paused") {
            elStatusPill.classList.add("status-paused");
            elStatusText.textContent = "PAUSED";
            elPauseBtn.disabled = true;
            elResumeBtn.disabled = false;
            elStopBtn.disabled = false;
        } else {
            elStatusPill.classList.add("status-idle");
            elStatusText.textContent = "LIVE READY";
            elPauseBtn.disabled = true;
            elResumeBtn.disabled = true;
            elStopBtn.disabled = true;
        }

        if (replayInfo) {
            const total = replayInfo.total_queued || 0;
            const processed = replayInfo.processed || 0;
            const pct = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
            elProgressFill.style.width = `${pct}%`;
            elProgressPct.textContent = `${pct}%`;
            elProgressLabel.textContent =
                total > 0
                    ? `Processed ${formatNumber(processed)} / ${formatNumber(total)} scores`
                    : "No active replay";
        }
    }

    function stopReplayTimer() {
        if (state.replayTimer !== null) {
            clearTimeout(state.replayTimer);
            state.replayTimer = null;
        }
    }

    async function scheduleNextReplayTick() {
        stopReplayTimer();
        if (state.replayStatus !== "playing") return;

        const profile = SPEED_PROFILES[elSpeedSelect.value] || SPEED_PROFILES["1x"];
        const epoch = state.clearEpoch;
        state.replayTimer = setTimeout(async () => {
            if (state.replayStatus !== "playing" || state.replayInFlight || epoch !== state.clearEpoch) return;
            state.replayInFlight = true;

            try {
                const res = await fetch("/api/replay/next", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ batch_size: profile.batchSize }),
                });
                if (epoch !== state.clearEpoch) return;
                const data = await res.json();
                if (!res.ok) {
                    showFeedback(data.error || "Replay error.");
                    setReplayUIState("idle");
                    return;
                }

                updateStatsUI(data.stats);
                updateChart(data.chart_series, data.stats.total_scores);
                if (state.order === "desc") {
                    state.historyPage = 1;
                }
                await fetchAndRenderHistory(false);

                if (data.status === "done") {
                    setReplayUIState("idle", data.replay);
                    showFeedback(
                        `Replay complete! Processed ${formatNumber(data.replay.total_queued)} scores.`,
                        "success"
                    );
                } else if (state.replayStatus === "playing") {
                    setReplayUIState("playing", data.replay);
                    scheduleNextReplayTick();
                }
            } catch (err) {
                showFeedback("Connection lost during replay.");
                setReplayUIState("paused");
            } finally {
                state.replayInFlight = false;
            }
        }, profile.intervalMs);
    }

    async function uploadReplayInChunks(file) {
        const CHUNK_BYTES = 1.5 * 1024 * 1024; // Keep well below Vercel's 4.5 MB request body limit
        const totalBytes = file.size;
        let offset = 0;
        let chunkIndex = 0;
        let lastData = null;

        while (offset < totalBytes) {
            let end = Math.min(totalBytes, offset + CHUNK_BYTES);
            if (end < totalBytes) {
                // Extend slightly to the next newline so numbers aren't split across chunks
                const lookaheadEnd = Math.min(totalBytes, end + 4096);
                const tailText = await file.slice(end, lookaheadEnd).text();
                const nlPos = tailText.indexOf("\n");
                if (nlPos !== -1) {
                    end += nlPos + 1;
                }
            }

            const chunkText = await file.slice(offset, end).text();
            const res = await fetch("/api/replay", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    mode: "prepare",
                    append: chunkIndex > 0,
                    filename: file.name,
                    chunk_text: chunkText,
                }),
            });
            const data = await res.json();
            if (!res.ok) {
                throw new Error(data.error || "Unable to parse replay chunk.");
            }
            lastData = data;
            offset = end;
            chunkIndex += 1;
        }
        return lastData;
    }

    async function startReplayFromSource({ file = null, useSample = false }) {
        stopReplayTimer();
        clearFeedback();

        try {
            let data;
            if (!useSample && file && file.size > 2.5 * 1024 * 1024) {
                showFeedback(`Uploading large dataset (${(file.size / (1024 * 1024)).toFixed(2)} MB) in chunks...`, "success");
                data = await uploadReplayInChunks(file);
            } else {
                const formData = new FormData();
                formData.append("mode", "prepare");
                if (useSample) {
                    formData.append("sample", "true");
                } else if (file) {
                    formData.append("file", file);
                } else {
                    showFeedback("Select a .txt or .csv file first.");
                    return;
                }

                const res = await fetch("/api/replay", {
                    method: "POST",
                    body: formData,
                });
                data = await res.json();
                if (!res.ok) {
                    showFeedback(data.error || "Unable to parse replay file.");
                    return;
                }
            }

            const skippedNote =
                data.invalid_count > 0 ? ` (${data.invalid_count} invalid tokens skipped)` : "";
            showFeedback(
                `Loaded ${formatNumber(data.total_queued)} scores from ${data.filename}${skippedNote}. Replaying sequentially...`,
                "success"
            );

            setReplayUIState("playing", data.replay);
            scheduleNextReplayTick();
        } catch (err) {
            showFeedback(err.message || "Failed to upload replay dataset to backend.");
        }
    }

    async function stopReplayOnBackend() {
        stopReplayTimer();
        try {
            await fetch("/api/replay/stop", { method: "POST" });
        } catch (err) {
            console.error("Failed to stop replay:", err);
        }
        setReplayUIState("idle", { total_queued: 0, processed: 0 });
    }

    // Clear All Workflow
    function openClearModal() {
        elClearModal.classList.remove("hidden");
    }

    function closeClearModal() {
        elClearModal.classList.add("hidden");
    }

    async function executeClearAll() {
        state.clearEpoch += 1;
        stopReplayTimer();
        closeClearModal();

        try {
            const res = await fetch("/api/clear", { method: "POST" });
            const data = await res.json();
            if (!res.ok) {
                showFeedback(data.error || "Failed to clear scoreboard.");
                return;
            }

            state.historyPage = 1;
            state.totalPages = 1;
            state.lastInsertedIndex = 0;

            setReplayUIState("idle", { total_queued: 0, processed: 0 });
            updateStatsUI(data.stats);
            updateChart([], 0);
            renderHistoryTable([]);
            updatePaginationUI(0);

            elScoreInput.value = "";
            clearFeedback();
            showFeedback("All heaps, history, chart, and replay state cleared.", "success");
        } catch (err) {
            showFeedback("Network error while resetting application state.");
        }
    }

    // Performance Benchmark
    async function runBenchmark() {
        const count = Number(elBenchSize.value);
        elRunBenchBtn.disabled = true;
        elRunBenchBtn.textContent = "Running...";
        elBenchBanner.textContent = `Benchmarking ${formatNumber(count)} scores on Python backend...`;

        try {
            const res = await fetch("/api/benchmark", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ count }),
            });
            const data = await res.json();
            if (!res.ok) {
                elBenchBanner.textContent = data.error || "Benchmark failed.";
                return;
            }

            elBenchHeapTime.textContent = `${data.two_heap_ms} ms (${data.two_heap_seconds}s)`;
            elBenchSortTime.textContent = `${data.repeated_sort_ms} ms (${data.repeated_sort_seconds}s)`;
            elBenchTotalScores.textContent = formatNumber(data.total_scores);

            const matchLabel = data.medians_match ? "Verified Exact Match" : "Mismatch";
            elBenchBanner.innerHTML =
                `Two-Heap Engine was <strong>${data.speedup_factor}x faster</strong> than Repeated Sorting ` +
                `across <strong>${formatNumber(data.total_scores)}</strong> scores ` +
                `(${matchLabel}, Final Median: <span class="mono">${formatMedian(data.final_median)}</span>).`;
        } catch (err) {
            elBenchBanner.textContent = "Network error while running benchmark.";
        } finally {
            elRunBenchBtn.disabled = false;
            elRunBenchBtn.textContent = "Run Benchmark";
        }
    }

    // Event Listeners
    function bindEvents() {
        elScoreForm.addEventListener("submit", (e) => {
            e.preventDefault();
            submitScore(elScoreInput.value);
        });

        elQuickChips.forEach((btn) => {
            btn.addEventListener("click", () => {
                const val = btn.getAttribute("data-quick-score");
                elScoreInput.value = val;
                submitScore(val);
            });
        });

        elClearBtn.addEventListener("click", openClearModal);
        elCancelClearBtn.addEventListener("click", closeClearModal);
        elConfirmClearBtn.addEventListener("click", executeClearAll);
        elClearModal.addEventListener("click", (e) => {
            if (e.target === elClearModal) closeClearModal();
        });

        elReplayFileInput.addEventListener("change", () => {
            const file = elReplayFileInput.files[0];
            if (file) {
                state.selectedFile = file;
                elSelectedFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
                elStartFileReplayBtn.disabled = false;
            }
        });

        // Drag and drop for replay file
        elDropzone.addEventListener("dragover", (e) => {
            e.preventDefault();
            elDropzone.classList.add("dragover");
        });
        elDropzone.addEventListener("dragleave", () => {
            elDropzone.classList.remove("dragover");
        });
        elDropzone.addEventListener("drop", (e) => {
            e.preventDefault();
            elDropzone.classList.remove("dragover");
            const file = e.dataTransfer.files[0];
            if (file) {
                state.selectedFile = file;
                elSelectedFileLabel.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
                elStartFileReplayBtn.disabled = false;
            }
        });

        elStartFileReplayBtn.addEventListener("click", () => {
            if (state.selectedFile) {
                startReplayFromSource({ file: state.selectedFile });
            }
        });

        elSampleReplayBtn.addEventListener("click", () => {
            startReplayFromSource({ useSample: true });
        });

        elPauseBtn.addEventListener("click", () => {
            if (state.replayStatus === "playing") {
                stopReplayTimer();
                setReplayUIState("paused");
            }
        });

        elResumeBtn.addEventListener("click", () => {
            if (state.replayStatus === "paused") {
                setReplayUIState("playing");
                scheduleNextReplayTick();
            }
        });

        elStopBtn.addEventListener("click", () => {
            stopReplayOnBackend();
            showFeedback("Replay stopped. Already inserted scores remain on the board.", "success");
        });

        elSpeedSelect.addEventListener("change", () => {
            if (state.replayStatus === "playing") {
                scheduleNextReplayTick();
            }
        });

        elHistoryOrderBtn.addEventListener("click", () => {
            state.order = state.order === "desc" ? "asc" : "desc";
            elHistoryOrderBtn.textContent = state.order === "desc" ? "Newest First" : "Oldest First";
            state.historyPage = 1;
            fetchAndRenderHistory(false);
        });

        elPrevPageBtn.addEventListener("click", () => {
            if (state.historyPage > 1) {
                state.historyPage -= 1;
                fetchAndRenderHistory(false);
            }
        });

        elNextPageBtn.addEventListener("click", () => {
            if (state.historyPage < state.totalPages) {
                state.historyPage += 1;
                fetchAndRenderHistory(false);
            }
        });

        elRunBenchBtn.addEventListener("click", runBenchmark);
    }

    // Initial Load from Backend Session
    async function bootstrap() {
        initChart();
        bindEvents();

        try {
            const statsRes = await fetch("/api/stats");
            if (statsRes.ok) {
                const statsData = await statsRes.json();
                updateStatsUI(statsData.stats);
                if (statsData.replay && statsData.replay.active) {
                    setReplayUIState("paused", statsData.replay);
                }
            }
            await fetchAndRenderHistory(true);
        } catch (err) {
            console.error("Failed to initialize dashboard:", err);
        }
    }

    document.addEventListener("DOMContentLoaded", bootstrap);
})();
