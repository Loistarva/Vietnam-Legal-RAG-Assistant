# Đối chiếu yêu cầu môn học

Đối chiếu với yêu cầu của Project 1 (Legal RAG) và các slide 14–20 (yêu cầu chung cho mọi project) trong tài liệu
"Presentation 3 — 10 Projects" của môn Legal AI. Cập nhật 07/12/2026.

| Yêu cầu | Trạng thái | Bằng chứng |
| --- | --- | --- |
| Project 1: Top-K retrieval recall ≥ 85% | **Chưa đạt**: Recall@5 0,778 trên Test v2, cấp Điều | [Test v2 official, mục Truy hồi](../reports/benchmark_v2/test_v2_official/README.md) |
| Project 1: Citation correctness | **Chưa đạt**: Citation Recall / Precision 0,631 / 0,641, mục tiêu BRD ≥ 0,80 | [Test v2 official](../reports/benchmark_v2/test_v2_official/README.md) |
| Project 1: Recall@5 · MRR | Đã đo: Recall@5 0,778, MRR@5 0,755 | [Test v2 official, mục Truy hồi](../reports/benchmark_v2/test_v2_official/README.md) |
| Slide 14 Tech stack | Đạt: Streamlit thay React; FastAPI; Qwen 2.5 7B qua Ollama và Gemini qua LiteLLM (PR #100); Elasticsearch và Qdrant | `frontend/streamlit_app.py`, `api/main.py`, `retrieval/config.yaml` |
| Slide 15 Kiến trúc tối thiểu | Đạt: Web UI → API → Router → Retrieval → kho văn bản → LLM → Grounding Gate, log có cấu trúc | [sơ đồ kiến trúc](../architecture/system_architecture.drawio), `monitoring/structured_logger.py` |
| Slide 16 Mô tả, nguồn, khối lượng, chất lượng dữ liệu | Đạt: Corpus v3 592 văn bản, 46.915 đoạn; nguồn chính vbpl.vn (408 văn bản), thuvienphapluat.vn (106), cổng thông tin Chính phủ, Tạp chí Tòa án; lỗi đã biết ghi theo từng bản phát hành | [release Corpus v3 đã vá](../reports/corpus_releases/corpus_20261207_0490d2d4744a.md) |
| Slide 16 Tách tập, ground truth, không chỉnh trên tập Test | Đạt: Dev v2 (300 câu có căn cứ, 60 câu âm) để chỉnh; Test v2 (150 + 60) đóng băng bằng hash và chỉ chạy một lần | `docs/freezes/test_v2/test_v2_freeze.json`, `docs/freezes/consumed_test_sets.json` |
| Slide 16 Annotation methodology | **Một phần**: Gold do Claude rà theo quy trình ghi trong báo cáo rà, Dev 5 xác nhận; không có người rà chéo độc lập, không tính Cohen's κ | [rà Gold Dev v2](../reports/benchmark_v2/dev_v2_gold_review/README.md), [rà Gold Test v2](../reports/benchmark_v2/test_v2_gold_review/README.md) |
| Slide 17 Baseline | Đạt: BM25, Dense, Hybrid, Hybrid + Reranker; LLM không RAG (zero-shot) so với RAG. So sánh câu trả lời với baseline chỉ có trên Corpus v1 (28 văn bản) | [baseline](baseline_report.md), `evaluation/results/metrics_A_B_results/` |
| Slide 18 Evaluation plan viết trước | Đạt: KPI và mục tiêu trong BRD, định nghĩa metric (13/11), quy trình Test v2 (SRS D-22, 03/12) có trước lượt chạy 06/12 | [BRD](BRD.md), [định nghĩa metric](../evaluation/metric_definitions_v1.md), [SRS](SRS.md) |
| Slide 18 Error analysis | Đạt: nguyên nhân từng trích dẫn trượt, Recall theo loại văn bản, router chặn nhầm, hướng sửa | [Test v2 official, mục Phân tích lỗi truy hồi](../reports/benchmark_v2/test_v2_official/README.md) |
| Slide 19 Demo có failure case | Đạt: câu hỏi thật (Dev v2) → xử lý → kết quả → trích dẫn → failure case (câu thừa kế bị từ chối nhầm) → kết quả đo | [runbook demo, mục 3](demo_runbook.md) |
| Slide 20 Checklist 7 yếu tố | Đủ 7 yếu tố có bằng chứng; Evaluation có số định lượng nhưng KPI truy hồi và trích dẫn chưa đạt | các dòng trên |
| Tóm tắt bản án (Project 5) | Có chức năng và có trong demo; chưa đo theo mục tiêu đánh giá của Project 5 | [runbook demo, mục 3](demo_runbook.md) |
