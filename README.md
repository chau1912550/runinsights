# Run Insights

Web nội bộ để xem và phân tích các lượt chạy của harness PLE (thư mục `hackathon` đặt cạnh repo này): lượt nào được
bao nhiêu điểm, vì sao mất điểm, tốn bao nhiêu tiền và thời gian, gọi model bao nhiêu lần, gọi tool nào bao nhiêu lần.

**Chỉ chạy ở máy.** Máy chủ nghe ở `127.0.0.1`, không tải phông hay thư viện từ mạng. Mọi thao tác ghi cấu hình harness
đều đi qua bản nháp, xem Diff, Leak Guard chặn rò đề/bộ chấm và sao lưu tự động trước khi ghi (có thể khóa chỉ đọc bằng
`RI_READONLY=1`). Tầng 2 của trang AI Gợi ý chỉ gọi ra ngoài khi bạn chủ động đặt `RI_AI_PROVIDER=anthropic` và bấm nút
phân tích (mặc định tắt). Repo này **công khai** và chỉ chứa mã web: máy chủ, giao diện, bộ kiểm thử dùng dữ liệu bịa. **Không bao
giờ commit** dữ liệu lượt chạy, phần chấm, đề bài, nhật ký hay gói harness (`team-harnesses/`): khi chạy, web hiện nội dung dẫn xuất
từ dataset và output của bộ chấm, nên những thứ đó chỉ ở trên máy từng người.

**Cách nhanh nhất:** chép [`PROMPT-AGENT.md`](./PROMPT-AGENT.md) đưa cho agent lập trình của bạn (Claude Code, Antigravity, Cursor…).
Agent kiểm máy, tải web, lắp kết quả của bạn vào rồi bật web. Web mở khi chưa có máy chủ hay chưa có lượt nào cũng hiện màn
"Bắt đầu" với chính prompt này (xem lại bất kỳ lúc nào ở `#/bat-dau`).

## Dùng cho lượt chạy của bạn (thành viên đội)

Repo chỉ chứa khung web (mã máy chủ, giao diện, bộ kiểm thử). Dữ liệu lượt chạy là của từng máy: web đọc lượt chạy trên máy bạn, không có kết quả hay nhật ký chạy của ai trong repo. Gói harness để so đồng nhất trong đội (`team-harnesses/`) cũng chỉ nằm trên máy và chuyển cho nhau qua kênh riêng của đội, không đẩy lên repo công khai này.

> **Cho AI Agent của thành viên đội:** xem đầy đủ sơ đồ thư mục, định dạng JSON, công thức điểm và lệnh xuất/kiểm tra đồng nhất 5 người tại **[`AGENT_SETUP.md`](./AGENT_SETUP.md)**.

1. Cần có: WSL (Ubuntu) với bộ kit PLE ở `/root/ple`, thư mục dự án `hackathon` (có `results/` do `tools/collect_results.py`
   sinh), Python 3 trong WSL. Không cần cài thư viện nào. Node chỉ cần khi sửa giao diện.
2. Tải về, đặt **cạnh** thư mục `hackathon` (cùng thư mục cha):

   ```powershell
   git clone https://github.com/chau1912550/runinsights.git run-insights
   ```

   Đặt chỗ khác thì chỉ đường bằng biến `HACKATHON_DIR` (đường dẫn kiểu WSL, ví dụ `/mnt/d/.../hackathon`).
3. Bật máy chủ trong WSL rồi mở http://localhost:8795 (đổi đường dẫn theo máy bạn):

   ```powershell
   wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư mục của bạn>/run-insights/server.py
   ```

4. Muốn ghi phát hiện của riêng bạn: chép `insights.example.json` thành `insights.json` rồi sửa.

**Web chỉ có số liệu khi máy bạn có lượt chạy theo đúng cách của dự án.** Trang mới tải về, chưa có lượt chạy nào, sẽ mở được nhưng
trống (0 bài, 0 lượt). Mỗi phần của web cần một nguồn trên máy bạn:

| Muốn thấy | Máy bạn phải có | Sinh ra bởi |
|---|---|---|
| Danh sách lượt, điểm, thời gian | `hackathon/results/<bài>/run-*/summary.json` | `tools/collect_results.py` của dự án hackathon |
| Tiền, số lần gọi model, tool, suy nghĩ | `/root/ple/api-trace/<nhãn>/calls.jsonl`, `state.json` | `tools/run_hermes_vertex.sh` (đi qua `tools/trace_proxy.py`) |
| Nhóm bài, cách chấm của 29 bài | `hackathon/docs/task-atlas.md` | Tài liệu nội bộ của dự án, không có trong repo này |
| Trang Skill & Tool | `hackathon/skills/`, `prompts/`, `hermes-harness/` | Mã harness của dự án |

Chạy bài bằng cách khác (gọi thẳng bộ kit, không qua các lệnh trên) thì web không thấy lượt đó.

Không có trong repo, mỗi người tự có trên máy (đã nằm trong `.gitignore`): `insights.json` (phát hiện), `profiles/` (các phiên bản
skill và prompt đã lưu), `suggestions-cache/` (kết quả AI Gợi ý), `HANDOFF.md` (sổ phiên làm việc). Trước khi đẩy mã lên, chạy
`git status` và kiểm không có tệp nào trong `results/`, `grader/` hay nhật ký lượt chạy bị thêm vào.

## Bật

Trong app Claude (dự án hackathon): cấu hình `run-insights` trong `hackathon/.claude/launch.json`, rồi mở http://localhost:8795.

Ngoài app:

```powershell
wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư-mục-của-bạn>/run-insights/server.py
```

Máy chủ phải chạy trong WSL vì nhật ký nằm ở `/root/ple`. Chạy bằng Python của Windows thì chỉ có dữ liệu `results/`, thanh
bên sẽ ghi "Thiếu nguồn". Các biến môi trường tùy chọn:
- `PORT` (mặc định `8795`), `HACKATHON_DIR`, `API_TRACE_ROOT`, `PLAN_TRACE_ROOT`
- `RI_PROFILES_DIR` (mặc định `./profiles`), `RI_TEAM_DIR` (mặc định `./team-harnesses`), `RI_CACHE_DIR` (mặc định `./suggestions-cache`), `RI_READONLY=1` (khóa nút áp dụng sang harness)
- Tầng 2 AI Gợi ý: `RI_AI_PROVIDER` (`none` mặc định | `mock` thử offline không gọi mạng | `anthropic`), `ANTHROPIC_API_KEY` (hoặc `RI_AI_API_KEY`), `RI_AI_MODEL` (mặc định `claude-sonnet-4-6`), `RI_AI_TIMEOUT` (mặc định `120` giây)

Kiểm phần đọc dữ liệu mà không bật máy chủ, kiểm đồng nhất harness 5 thành viên và chạy kiểm thử đơn vị:

```powershell
wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư-mục-của-bạn>/run-insights/selfcheck.py
wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/<thư-mục-của-bạn>/run-insights/team_harness.py check
wsl -d Ubuntu-24.04 -u root -- bash -c "cd /mnt/d/<thư-mục-của-bạn>/run-insights && python3 -m unittest discover -s tests"
```

## Sáu trang (5 mục chính trên navbar)

| Địa chỉ | Trang | Có gì |
|---|---|---|
| `#/` | Tổng quan | Banner Live Monitor khi có lượt đang chạy; câu kết luận; bộ lọc bài (đủ 29 bài) và harness (mặc định `@hermes`); 5 số chính; ma trận Bài × Cấu hình; điểm từng lượt theo bài; tiền và điểm; tool được gọi nhiều nhất; bảng mọi lượt; "Khác" tối đa 5 ý |
| `#/bai` | Bài & lượt chạy | Bảng đầy đủ **29 bài PLE** kèm bộ lọc (tìm nhanh, Đã chạy / Chưa chạy, Thiết kế / Thẩm tra, Nhóm A–D); mỗi bài mở được bảng con liệt kê từng lượt chạy **Hermes** cụ thể (cấu hình, điểm, lý do mất điểm, tiền, thời gian, link mở lượt & so lượt) |
| `#/luot/<bài>/<thư mục lượt>` | Một lượt | Câu kết luận; 6 số; **Vì sao được điểm này** (đẩy lên ngay dưới KPI); **Gợi ý hàng đầu** (Top 3 + đưa bản vá sang Skill & Tool); **Đề bài ↔ Bài nộp** (tóm tắt đề, deliverables + preview, lời kết & cảnh báo 429 ghi đè); từng lời gọi model kèm dải điểm nghẽn; tool đã gọi; token |
| `#/so?bai=<bài>` | So các lượt cùng bài | Danh sách chọn đủ **29 bài PLE**, chỉ giữ các lượt **Hermes** (không lẫn `agy`/`cc`); câu kết luận; bảng mỗi lượt một cột, số tốt nhất in đậm (chép Markdown); **Cấu hình đã khác gì (Skill & Tool)**; bốn số đo; tool; điểm mất chung/riêng; **Gợi ý hàng đầu**; "Khác" |
| `#/cau-hinh` | Skill & Tool | Danh sách skill/tool kèm thống kê thực tế (`skill_view`, tỉ lệ lỗi, `calculator`); tab `A1–B6` soi code tool/hook; trình sửa trực tiếp + Diff + Leak Guard chặn rò đề/bộ chấm; lưu hồ sơ phiên bản (`profiles/v1, v2…`), Rollback và nút "Áp dụng sang harness" (có sao lưu, chặn khi có lượt đang chạy) |
| `#/team` | Harness Đội (5) | So sánh đồng nhất harness của **5 thành viên** (mã và tên đặt trong `team-harnesses/members.json` trên máy, mặc định `tv1` … `tv5`) trên **1 bảng duy nhất**: mã hash tổng, 6 biến `env`, 7 lớp tệp (`config/core/prompts/skills/plugins/toolkit/engtools`), soi Diff từng dòng giữa 2 người và nút xuất gói harness sạch của máy hiện tại |
| `#/bat-dau` | Bắt đầu | Tự hiện khi chưa có máy chủ hay chưa có lượt nào: 3 bước và prompt cho agent (hiện dần từng chữ, nút Sao chép) |
| `#/goi-y` | AI Gợi ý | Bộ lọc 4 nhóm (*Tăng điểm / Tăng tốc / Kiến thức / Đề & Output*), bài và harness; Tầng 1 chạy luật cục bộ tức thì (0 USD); Tầng 2 phân tích sâu bằng AI theo yêu cầu (xem trước payload đã ẩn danh, qua Leak Guard trước khi gửi và sau khi nhận, lưu cache trong `suggestions-cache/`); nút "Đưa vào bản nháp Skill & Tool" nạp thẳng vào Diff |

Phím: `Ctrl K` tìm lượt; trên biểu đồ lời gọi dùng mũi tên trái, phải, Home, End.

## Dữ liệu lấy từ đâu

| Thứ | Nguồn | Ghi chú |
|---|---|---|
| Danh sách lượt, điểm, trạng thái, thời gian | `hackathon/results/<bài>/run-*/summary.json` | Do `tools/collect_results.py` sinh |
| Nhận xét của người review | mục "Nhận xét" trong `summary.md` | |
| Lời kết của model | `final_message.md` | |
| Tiền, lời gọi model, tool, token, suy nghĩ | `/root/ple/api-trace/<nhãn>/calls.jsonl`, `state.json`, `harness.txt`, `variant.txt` | Chỉ lượt chạy qua API (có từ 08/12). Ghép với lượt trong `results/` theo bài, tên harness và giờ bắt đầu lệch dưới 6 phút |
| Tool và ghi chú kỹ thuật của lượt chạy bằng gói | `/root/ple/traces/<giờ>-task/events.jsonl`, `meta.json` | Có từ 06/12; không có từng lời gọi model, không đo tiền |
| Vì sao mất điểm | `results/<bài>/run-*/grader/` | **Chỉ mở cho lượt có trong `grader-allow.json`** |
| Phát hiện do người rút ra | `insights.json` | Mỗi dòng phải có nguồn trong sổ của hackathon |

Thiếu nguồn nào thì trang ghi "chưa có" hoặc "không đo"; không ước tính, không bịa.

Hai luật tính điểm web áp đúng theo dự án hackathon:
- Bài có judge (danh sách lấy từ bảng "Điểm tốt nhất mỗi bài" của `results/INDEX.md`): lượt chấm bằng judge khác `claude-opus-5-5`
  hiện là "judge tạm" và không được tính vào điểm cao nhất, thứ hạng, trung bình (cùng luật với `tools/collect_results.py`).
- Bài dạng gói: điểm = `0,4 × mean_p + 0,6 × hard_rate × objective_raw`, ba số lấy thẳng từ `grader/metrics.json`; trang so kết quả
  với `reward` và báo nếu lệch.

## Quyền đọc phần chấm

`grader-allow.json` quyết định máy chủ được mở thư mục `grader/` của lượt nào:

```json
{ "harness_prefixes": ["hermes"], "runs": ["<bài>/<thư mục lượt>"] }
```

Hiện tại: mọi lượt có harness bắt đầu bằng `hermes` (chủ repo quyết ngày 2026-12-15). Lượt khác hiện "chưa đọc phần chấm". Muốn mở thêm
một lượt, thêm mã của nó (đúng như trên địa chỉ trang lượt) vào `runs`. Nội dung phần chấm chỉ để người phân tích; không đưa vào
skill, prompt hay tool của harness.

## Thêm một phát hiện

Thêm một mục vào cuối `items` của `insights.json`: `task`, `runs` (số lượt), `text`, `meaning` (nghĩa là gì với quyết định), `source`
(dòng nào trong `LESSONS.md`, `HANDOFF.md` hay `summary.md`), `overview` (`true` thì hiện ở mục "Khác" của trang tổng quan, trang lấy 4 mục
đầu cộng một mục tự đếm về `calculator`). Không cần bật lại máy chủ.

## Giao diện (Modular Workbench · React + Tailwind)

Mã nguồn giao diện nằm trong `frontend/` (React 19 + TypeScript + Vite 6 + Tailwind CSS v4 + `lucide-react`) theo phong cách **Modular Workbench** (shadcn-admin + Tremor + Langfuse + Braintrust), build tĩnh hoàn toàn offline ra `static/` (không tải phông hay CDN ngoài).

Sau khi chỉnh giao diện, biên dịch lại ra `static/`:

```powershell
cd frontend
npm run typecheck
npm run build
```

## Tệp

| Tệp | Việc |
|---|---|
| `server.py` | Máy chủ HTTP và đấu nối API (Python chuẩn, không cần cài gì) |
| `run_extras.py` | Lõi thuần Pha 1: phân loại bài, ngữ cảnh đề bài, deliverables, điểm nghẽn, Live Monitor |
| `leak_guard.py` | Lõi thuần Pha 2: 5 luật chặn rò đề/bộ chấm (`grader-path`, `grader-code`, `rubric-quote`, `task-name`, `task-phrase`) |
| `profiles_store.py` | Lõi thuần Pha 2: đọc/lưu phiên bản hồ sơ `profiles/`, Diff, Rollback và áp dụng sang harness có sao lưu |
| `team_harness.py` | Lõi thuần & CLI đồng bộ đội: xuất gói harness sạch (whitelist + chặn secret), so sánh đồng nhất 5 thành viên (`team-harnesses/`) và tính Diff từng dòng |
| `integrity_audit.py` | Lõi thuần kiểm tra chống rò đề/rubric/đáp án (`Confidence 0%–100%`) trên prompt, skill, code tool/hook và `calls.jsonl` |
| `PROMPT-AGENT.md` | Prompt dán cho agent của thành viên: kiểm máy, tải web, lắp kết quả, bật và kiểm (cũng hiện ở màn Bắt đầu) |
| `AGENT_SETUP.md` | Hướng dẫn chuẩn cho AI Agent của đồng đội về đặt dữ liệu, format, công thức và xuất/kiểm tra harness 5 người |
| `tools/publish_public.sh` | Đẩy bản mã sạch lên repo công khai: chặn tên bài thật, tên thành viên, khóa và tệp dữ liệu trước khi đẩy |
| `advisor.py` | Lõi thuần Pha 3: luật chẩn đoán Tầng 1 (4 nhóm) + ẩn danh payload, cache, gọi AI Tầng 2 và lọc Leak Guard hai chiều |
| `selfcheck.py` | In ra những gì máy chủ sẽ trả cho cả 3 pha, để kiểm nhanh |
| `grader-allow.json`, `task-kinds.json`, `insights.json` | Quyền đọc phần chấm; ghi đè phân loại bài; phát hiện do người viết kèm nguồn |
| `frontend/src/` | Mã nguồn giao diện Modular Workbench (React + TypeScript + Tailwind v4): `Shell.tsx`, `ui.tsx`, `Charts.tsx`, `TopSuggestionsBar.tsx`, và 6 trang (`OverviewPage`, `TasksPage`, `ComparePage`, `RunDetailPage`, `StudioPage`, `SuggestionsPage`) |
| `static/` | Bản build tĩnh offline do Vite xuất ra (`index.html`, `assets/index-*.js`, `assets/index-*.css`) để `server.py` phục vụ trực tiếp |
| `tests/test_*.py` | Bộ kiểm thử đơn vị & tích hợp cho `run_extras`, `leak_guard`, `profiles_store`, `advisor` và API máy chủ |

## Luật thiết kế đã áp

- Thứ tự mỗi trang theo luật trình bày của đội (15/12): kết luận, số liệu, "Khác".
- Điều hướng luôn hiện ở thanh bên; trang đang mở khác hai cách (nền và vạch cạnh, kèm chữ đậm); không lặp một menu ở hai chỗ.
- Trang tổng quan mở bằng tối đa 5 số, mỗi số có mốc so; trạng thái luôn có chữ, không chỉ dựa vào màu; thanh bên luôn ghi giờ đọc dữ liệu.
- Một cặp nút, một kiểu thẻ, một họ bo góc (4, 6, 8), một màu nhấn; không kính mờ, không tím; chữ đọc từ 15px, ô nhập 16px, vòng focus 2px.
- Biểu đồ theo skill `dataviz`: nét mảnh, đầu dữ liệu bo 4px, khe 2px giữa các mảng, lưới liền nét mảnh, chữ không mang màu dữ liệu, mỗi số đo
  một thang riêng (không hai trục), rê chuột và focus bàn phím cho cùng nội dung, bảng bên dưới có đủ số của biểu đồ.
- Chuyển động: mỗi trang vào một lần khi mở, cột và thanh mọc từ gốc, số đếm lên; không gì chuyển động theo cuộn; tắt hết khi máy bật
  "giảm chuyển động" (`prefers-reduced-motion`).
