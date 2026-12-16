# AGENT_SETUP.md — Hướng dẫn cấu hình dữ liệu & đồng bộ Harness cho AI Agent của thành viên đội

> **Bản ngắn để dán cho agent:** [`PROMPT-AGENT.md`](./PROMPT-AGENT.md). Tệp này là bản đầy đủ.
>
> **Mục đích:** Khi một thành viên đội clone repo `runinsights` về máy (đặt tên thư mục `run-insights`), hãy yêu cầu AI Agent (Claude, Antigravity, Cursor, Codex...) đọc tệp này đầu tiên. Làm đúng các chuẩn dưới đây để toàn đội dùng **cùng định dạng dữ liệu, cùng công thức điểm, cùng cách hiển thị**, đồng thời **tuyệt đối không làm lộ dữ liệu chạy cá nhân lên GitHub**.

---

## 1. Nguyên tắc bất di bất dịch về quyền riêng tư dữ liệu

| Nơi lưu | Bao gồm những gì | Có được commit / push lên Git? |
| :--- | :--- | :---: |
| **Chỉ nằm ở máy cá nhân** | `hackathon/results/`, `grader/`, `docs/tasks/`, `/root/ple/api-trace/`, `/root/ple/traces/`, `insights.json`, `profiles/`, `suggestions-cache/`, `HANDOFF.md`, `.env`, API keys | **TUYỆT ĐỐI KHÔNG** (đã khóa trong `.gitignore`) |
| **Repo công khai `runinsights`** | Chỉ mã nguồn web (máy chủ, giao diện, bộ kiểm thử dữ liệu bịa) | **CÓ** |
| **Chỉ trong đội, qua kênh riêng** | Gói harness sạch của từng thành viên trong `team-harnesses/<mã>/` (sinh bằng `team_harness.py export`) và `team-harnesses/members.json` (mã và tên thành viên) | **KHÔNG** đẩy lên repo công khai (đã nằm trong `.gitignore`) |

---

## 2. Đặt thư mục ở đâu để Run Insights tự nhận ngay?

Đặt `run-insights` **nằm cạnh** thư mục dự án `hackathon` trong cùng một thư mục cha:

```text
<thư-mục-dự-án>/
├── hackathon/                          # Bộ bài + harness + kết quả chạy riêng của máy bạn
│   ├── docs/
│   │   ├── task-atlas.md               # Bảng 29 bài (Nhóm A/B/C/D, cách chấm)
│   │   └── tasks/de/<ngành>/<mã-bài>/  # DE-BAI.md, THONG-TIN.md, ho-so/
│   ├── hermes-harness/                 # submission.yaml, serve.py, routing.py, plugins/, toolkit/, engtools/
│   ├── prompts/                        # task-agent.md, task-agent-lean.md
│   ├── skills/                         # *.md (các skill tổng quát)
│   └── results/                        # Kết quả đã gom của máy bạn (KHÔNG push vào run-insights)
│       ├── INDEX.md                    # Bảng "Điểm tốt nhất mỗi bài"
│       └── <mã-bài>/run-NN__YYYYMMDD-HHMM__<harness>__<model>/
└── run-insights/                       # Repo này
    ├── server.py
    ├── team_harness.py
    └── team-harnesses/
        ├── members.json                # mã và tên 5 thành viên (chỉ trên máy; thiếu thì mặc định tv1 … tv5)
        └── <mã-thành-viên>/            # gói harness của từng người (chỉ trên máy)
```

Nếu thư mục `hackathon` đặt ở vị trí khác, khai báo các biến môi trường khi bật máy chủ (đường dẫn kiểu POSIX trong WSL):

```bash
export HACKATHON_DIR="/mnt/d/<duong-dan-cua-ban>/hackathon"
export API_TRACE_ROOT="/root/ple/api-trace"      # mặc định
export PLAN_TRACE_ROOT="/root/ple/traces"        # mặc định
export RI_PROFILES_DIR="./profiles"              # lưu phiên bản skill/prompt cục bộ của máy bạn
export RI_TEAM_DIR="./team-harnesses"            # gói harness 5 thành viên để so đồng nhất
export PORT=8795                                 # mặc định
```

---

## 3. Định dạng tệp dữ liệu bắt buộc (cùng format & công thức)

Để giao diện Run Insights hiển thị đầy đủ điểm, phân tích mất điểm, tiền, số bước, điểm nghẽn và `Confidence`, AI Agent của bạn cần giữ nguyên **đúng tên tệp và cấu trúc JSON** sau:

### 3.1. Kết quả mỗi lượt chạy (`hackathon/results/<mã-bài>/<thư-mục-lượt>/`)
Tên thư mục lượt bắt buộc theo mẫu: `run-NN__YYYYMMDD-HHMM__<harness>__<model>` (ví dụ: `run-04__20261216-0103__hermes-harness__gemini-4-neon`).

1. **`summary.json`** (do `tools/collect_results.py` của dự án `hackathon` sinh ra):
   ```json
   {
     "task": "demo-cable-sizing",
     "run": 4,
     "date": "2026-12-16 01:03",
     "harness": "hermes-harness",
     "model": "gemini-4-neon",
     "judge": "claude-opus-5-5",
     "score": 0.75,
     "measured": true,
     "status": "ok",
     "seconds": 3000,
     "tokens": { "input": 9000000, "cache": 8000000, "output": 300000 },
     "deliverables": true
   }
   ```
2. **`summary.md`**: có mục `## Nhận xét` nếu muốn hiện ghi chú đánh giá của người review.
3. **`final_message.md`**: lời kết cuối cùng của model.
4. **`deliverables/`**: tệp bài nộp thật để xem trước trong tab `Đề bài ↔ Bài nộp`.
5. **`grader/`**: chứa `grade.json` / `metrics.json` / `reward.json` (chỉ mở cho các lượt khớp `grader-allow.json`, mặc định mọi harness bắt đầu bằng `hermes`).

### 3.2. Nhật ký API để đo tiền, tool, bước & suy nghĩ (`/root/ple/api-trace/<nhãn>/`)
Sinh tự động khi chạy qua `tools/run_hermes_vertex.sh` (đi qua `tools/trace_proxy.py`):
- `calls.jsonl`: mỗi dòng là 1 lượt gọi model (`i`, `at`, `secs`, `tok`, `usd`, `tools`, `thought`...).
- `state.json`, `task.txt`, `harness.txt`, `variant.txt`, `run.out`.
- **Quy tắc tự động ghép lượt:** `server.py` ghép nhật ký API với thư mục trong `results/` khi **trùng `task` + trùng `harness` + giờ bắt đầu lệch dưới 6 phút (`MATCH_SEC = 360`)**.

### 3.3. Công thức tính điểm & quy chuẩn hiển thị dùng chung
- **Lọc giám khảo chuẩn:** Chỉ lượt có `judge == "claude-opus-5-5"` (đối với các bài có judge trong `results/INDEX.md`) mới tính vào điểm cao nhất, thứ hạng và trung bình. Lượt dùng judge khác được gắn nhãn *"judge tạm"*.
- **Công thức bài dạng gói (nhóm tính toán tối ưu):**
  $$\text{score} = 0.4 \cdot \bar{p} + 0.6 \cdot [h = 1] \cdot O'$$
  (đọc trực tiếp từ `grader/metrics.json` / `grade.json` và đối chiếu chéo với `reward`).
- **Bộ lọc mặc định trên giao diện:** Trang **29 Bài (`#/bai`)** và **So sánh lượt (`#/so`)** mặc định chỉ giữ các lượt **Hermes** (`family == "hermes"`), không trộn lẫn `agy`/`cc`.
- **Chỉ số chống rò đề (`Confidence 0%–100%`):** Quét 3 tầng: `prompts/ + skills/` (Leak Guard 5 luật), mã nguồn `hermes-harness/plugins/* + routing.py`, và nhật ký chạy `calls.jsonl`.

---

## 4. Khởi chạy & tự kiểm tra trên máy thành viên

```powershell
# 1. Tự kiểm đọc dữ liệu (không cần bật server)
wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư-mục-của-bạn>/run-insights/selfcheck.py

# 2. Chạy bộ kiểm thử đơn vị
wsl -d Ubuntu-24.04 -u root -- bash -c "cd /mnt/d/<thư-mục-của-bạn>/run-insights && python3 -m unittest discover -s tests"

# 3. Bật Run Insights và mở http://localhost:8795
wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư-mục-của-bạn>/run-insights/server.py
```

---

## 5. Quy trình đồng bộ & kiểm tra đồng nhất Harness của 5 thành viên

Mã và tên 5 thành viên nằm trong `team-harnesses/members.json` trên máy (dạng `{"members": [{"id": "tv1", "name": "…"}, …]}`); thiếu tệp này thì mặc định `tv1` … `tv5`. Tệp và các gói harness không lên repo công khai: chuyển cho nhau qua kênh riêng của đội.

### Cách xuất gói harness sạch của bạn (không dính dữ liệu cá nhân)
Chạy trong WSL (thay `tv2` bằng mã của bạn trong `members.json`):

```bash
cd /mnt/d/<thư-mục-của-bạn>/run-insights
python3 team_harness.py export --member tv2 --hackathon /mnt/d/<thư-mục-của-bạn>/hackathon --note "Bản harness hiện tại"
```

*(Hoặc mở trang **Harness Đội** tại `http://localhost:8795/#/team` và bấm nút **Xuất gói máy này**.)*

Lệnh `export` tự động thực thi **3 chốt chặn an toàn bằng mã chạy**:
1. **Whitelist nghiêm ngặt:** chỉ xuất `hermes-harness/submission.yaml`, lõi `hermes-harness/*.py`, `task_env/`, `prompts/`, `skills/*.md`, `plugins/` (trừ `_example*`), `toolkit/`, `engtools/`. **Tuyệt đối không bao giờ đọc** `results/`, `grader/`, `docs/tasks/`, `api-trace/`, `.env`.
2. **Chặn cứng bí mật:** từ chối xuất ngay nếu phát hiện API key (`AIza...`, `sk-...`, `ghp_...`, private key) và lọc bỏ mọi biến env chứa `SECRET/TOKEN/KEY/PASS`.
3. **Chuẩn hóa xuống dòng LF (`\n`):** máy Windows và Linux/WSL sinh ra cùng 1 mã SHA-256 nếu nội dung giống nhau.

### Kiểm tra đồng nhất cả 5 người trên 1 bảng
- **Trên giao diện web:** mở **`http://localhost:8795/#/team`** → xem 1 bảng tổng hợp so sánh đủ 5 người (Mã hash tổng, 6 biến `env`, 7 lớp thành phần, chi tiết từng tệp lệch và nút **Diff** từng dòng giữa 2 người bất kỳ).
- **Trên terminal / cho AI Agent tự kiểm:**
  ```bash
  python3 team_harness.py check
  ```
  - Trả về **`exit code 0`** khi và chỉ khi **đủ 5/5 thành viên đã nạp gói và đồng nhất 100%** (có thể dùng chung 1 harness).
  - Trả về **`exit code 1`** nếu còn thiếu thành viên hoặc phát hiện tệp/cấu hình bị lệch (kèm danh sách chính xác các tệp lệch).

### Checklist bắt buộc trước khi `git push`
```bash
git status
```
Chỉ được phép thấy thay đổi trong mã nguồn web. **Dừng ngay** nếu thấy bất kỳ tệp nào thuộc `results/`, `grader/`, `profiles/`, `insights.json`, `HANDOFF.md`, `team-harnesses/` hoặc `.env`. Người giữ repo đẩy bản công khai bằng `bash tools/publish_public.sh` (tự chặn tên bài thật, tên thành viên, khóa và tệp dữ liệu).
