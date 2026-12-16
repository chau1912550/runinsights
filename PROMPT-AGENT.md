Bạn là agent lập trình trên máy của tôi. Việc của bạn: cài web Run Insights, lắp kết quả các lượt chạy harness PLE của tôi vào web, bật web lên và báo lại tôi xem được gì.

## Luật (không được vi phạm)
- Không đọc, in hay dán khóa, token, mật khẩu (`.env`, `local.env`, `*.key`). Chỉ được ghi "đã có / chưa có".
- Không chạy lượt mới, không gọi API trả tiền. Chỉ đọc kết quả đã có trên máy.
- Không sửa harness, skill hay prompt của tôi. Bạn chỉ được ghi vào: thư mục `run-insights/`, và script chuyển đổi (nếu cần) trong thư mục dự án của tôi.
- Không đưa dữ liệu lượt chạy lên GitHub: không `results/`, `grader/`, `api-trace/`, đề bài, `profiles/`, `insights.json`, `team-harnesses/`. Repo `runinsights` là công khai.
- Không chép nội dung đề, đáp án hay phần chấm vào skill, prompt hay tool của harness.

## Bước 0 · Kiểm máy trước khi làm (báo tôi rồi mới sang bước 1)
Trả lời bằng một bảng ngắn:
1. Hệ điều hành; có WSL (Ubuntu) không; `python3 --version` trong WSL (cần 3.10 trở lên); có `git` không.
2. Thư mục dự án PLE của tôi ở đâu (thường tên `hackathon`), trong đó có `results/` không, có bao nhiêu thư mục `results/*/run-*`.
3. Có `/root/ple/api-trace/` trong WSL không, có bao nhiêu thư mục con chứa `calls.jsonl`.
4. Lượt chạy của tôi đang nằm ở đâu và theo dạng nào, nếu khác dạng ở bước 2.
Nếu thiếu thứ gì thì nói thiếu gì và đề xuất cách bù. Không tự cài phần mềm khi tôi chưa đồng ý.

## Bước 1 · Tải web
Đặt `run-insights` cạnh thư mục `hackathon` (cùng thư mục cha):
```
git clone https://github.com/chau1912550/runinsights.git run-insights
```
Web chỉ cần Python 3 (thư viện chuẩn), không cần `pip install`. Node chỉ cần khi sửa giao diện.

## Bước 2 · Lắp kết quả (phần bắt buộc)
Web đọc `<HACKATHON_DIR>/results/<mã-bài>/run-NN__YYYYMMDD-HHMM__<harness>__<model>/summary.json`. Mỗi lượt một thư mục.
- Nếu máy tôi có repo hackathon của đội: chạy `python3 tools/collect_results.py` trong WSL. Lệnh này tự sinh đúng dạng, không cần làm gì thêm.
- Nếu lượt chạy nằm chỗ khác (ví dụ thư mục `runs/` của bộ kit): viết một script chuyển đổi trong thư mục dự án của tôi (không viết trong `run-insights/`). Script chỉ đọc lượt cũ, ghi ra `results/` theo dạng dưới; chạy lại nhiều lần vẫn ra cùng kết quả.

`summary.json` tối thiểu:
```json
{
  "task": "<mã-bài>",
  "run": 1,
  "date": "2026-12-16 01:03",
  "harness": "hermes-harness",
  "model": "gemini-4-neon",
  "judge": "claude-opus-5-5",
  "score": 0.75,
  "measured": true,
  "status": "ok",
  "seconds": 3000,
  "tokens": {"input": 9000000, "cache": 8000000, "output": 300000},
  "deliverables": true
}
```
- `date` dạng `YYYY-MM-DD HH:MM`, giờ bắt đầu lượt. `status` là `ok` khi chấm xong, còn không thì ghi lỗi ngắn. `measured` là `true` khi có điểm thật.
- Tùy chọn, có thì web hiện thêm: `final_message.md` (lời kết của model), `deliverables/` (tệp nộp), `grader/` (`grade.json` hoặc `metrics.json`, `paper_score.json`, `reward.txt`, chép nguyên từ bộ chấm của bộ kit).
- Phần chấm chỉ hiện cho harness có tên bắt đầu bằng `hermes`. Muốn mở thêm thì sửa `run-insights/grader-allow.json`.
- Muốn có cột nhóm bài và cách chấm thì đặt `docs/task-atlas.md` (bảng "Bảng 29 bài") trong thư mục hackathon. Không có thì web ghi "chưa có".

## Bước 3 · Nhật ký API (tùy chọn: tiền, số lần gọi model, tool, từng bước, sự cố máy)
Web đọc `/root/ple/api-trace/<nhãn>/` trong WSL (đổi bằng biến `API_TRACE_ROOT`). Các lượt chạy bằng `tools/run_hermes_vertex.sh` của đội tự có thư mục này. Mỗi nhãn cần:
- `task.txt` (mã bài) và `harness.txt` (tên harness, phải trùng `harness` trong `summary.json`).
- `calls.jsonl`: mỗi dòng là một lần gọi model, gồm `i`, `t` (giây epoch), `secs`, `path`, `status`, `tokens` (`prompt`, `cached`, `output`, `thoughts`), `usd`, `calls` (danh sách `{name, args}`), `sent`, `thoughts`, `text`, `error`. Lần bị chặn ghi `"blocked": true`.
- `state.json` (`started` dạng `YYYY-MM-DD HH:MM:SS`, `cap_usd`, `spent_usd`) và `run.out` (có chữ `eval exit` khi lượt xong).
- Có thêm `proxy.log` và `litellm-4100.log` thì web đếm được yêu cầu treo và yêu cầu ngoài sổ tiền.
Web ghép nhật ký với `results/` khi cùng mã bài, cùng harness và giờ bắt đầu lệch dưới 6 phút. Không có nhật ký thì web vẫn chạy, chỉ thiếu các cột này.

## Bước 4 · Bật web
Chạy trong WSL, vì nhật ký nằm ở `/root/ple`. Đổi đường dẫn theo máy:
```
wsl -d Ubuntu-24.04 -u root -- bash -c "cd /mnt/<ổ>/<đường-dẫn>/run-insights && HACKATHON_DIR=/mnt/<ổ>/<đường-dẫn>/hackathon python3 server.py"
```
Rồi mở http://localhost:8795. Máy chủ chỉ nghe ở `127.0.0.1`. Chạy bằng Python của Windows thì chỉ có dữ liệu `results/`.

## Bước 5 · Kiểm rồi báo tôi
1. `python3 selfcheck.py` trong thư mục `run-insights` (không cần bật máy chủ): đọc số bài, số lượt, số nhật ký ghép được.
2. `python3 -m unittest discover -s tests`: phải qua hết.
3. Mở web, so số lượt trên trang Tổng quan với số thư mục `run-*` đã đếm ở bước 0.
4. Báo tôi một bảng: số bài, số lượt, số lượt có nhật ký, số lượt có phần chấm, lượt điểm cao nhất, các lượt có "Sự cố máy", và những gì còn thiếu kèm cách bù.

## Bước 6 · Trước mọi lần `git push` từ `run-insights`
Chạy `git status`. Chỉ được thấy thay đổi trong mã web. Thấy bất kỳ tệp nào thuộc `results/`, `grader/`, nhật ký, `profiles/`, `insights.json`, `HANDOFF.md`, `team-harnesses/` hay `.env` thì dừng lại và báo tôi.
