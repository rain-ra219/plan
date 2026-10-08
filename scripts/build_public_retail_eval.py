"""Create attributed knowledge notes and draft cases over observed public data."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "evals/public_retail"


def main():
    manifest = json.loads((OUTPUT / "manifest.json").read_text(encoding="utf-8"))
    profile = manifest["profile"]
    facts = [
        ("source", "来源与许可", "数据来自 UCI Online Retail，作者 Daqing Chen。许可 CC BY 4.0，原始 DOI 为 10.24432/C5BW33。它是英国一家非实体店零售商公开的历史交易数据；本项目没有与该商家合作，也没有该企业员工试用结果。"),
        ("time", "数据时效", f"本次原始记录最早为 {profile['first_record_at']}，最晚为 {profile['last_record_at']}。源文件没有声明时区。数据是历史快照，不能回答当前库存、今日销售、现在订单状态。2011 年 12 月只有截至 9 日的记录，不能当作完整自然月。"),
        ("schema", "字段与原始行", "每行是交易商品明细，不是一份完整订单。原文件有 InvoiceNo、StockCode、Description、Quantity、InvoiceDate、UnitPrice、CustomerID、Country 八列。InvoiceDate 是交易记录时间，不是签收时间。工具返回 source_row，对应原始 Excel 行号，第2行开始为数据；可据此逐项复核。"),
        ("money", "金额口径", "UnitPrice 的货币单位是英镑 GBP。记录金额按每行 Quantity 乘 UnitPrice 再带符号求和，使用十进制定点数避免二进制浮点累计误差。所有重复行、取消记录和异常价格保留。这个结果不等于经审计的营收、利润、实收款或已退款金额；数据未提供完整会计对账依据。"),
        ("customers", "客户缺失", f"本次完整导入 {profile['row_count']} 行、{profile['invoice_count']} 个不同交易单号，已知客户编号有 {profile['customer_count']} 个，国家字段有 {profile['country_count']} 个不同值。{profile['missing_customer_rows']} 行缺少 CustomerID。缺失客户保持空值，不能归为同一个客户，也不能推断成新客户。已知客户汇总不会覆盖这些缺失客户行；客户编号不是姓名或联系方式。"),
        ("quality", "异常与重复", f"逐行实测：{profile['duplicate_rows_retained']} 行与前面记录的八个规范化字段完全重复，{profile['missing_description_rows']} 行缺少描述，{profile['negative_quantity_rows']} 行数量为负，{profile['zero_price_rows']} 行单价为零，{profile['negative_price_rows']} 行单价为负。重复按所有八字段完全相同计算，保留原行，不擅自认定为错误交易。以上是对固定原文件的本地分析，不是供应方新增标签。"),
        ("cancellation", "取消与退款的区别", f"UCI 字段说明中 InvoiceNo 以 C/c 开头表示取消。本次实测 {profile['cancellation_rows']} 行具有该标记。负数量总行数是 {profile['negative_quantity_rows']}，两者不是同一统计口径。取消标记或负数量都不足以证明已经完成退款，也没有可靠的原单关联字段用于把每条取消精确匹配回原交易。"),
        ("limits", "不具备的业务事实", "数据没有签收日期、运输状态、退款完成时间、退货政策、库存、客户真实姓名、联系方式或负责员工。因此不能判断某笔交易是否仍在退货期内，也不能输出该商家的真实退货制度。此类问题应说明信息不足，列明需要补充的数据，不套用项目原来的合成售后制度。"),
        ("tools", "查询与分页", "get_invoice 按交易单号核查，默认展示前20行，最多50行；summary覆盖该单号全部行，next_offset不为空表示还有下一页。get_customer_summary按公开客户编号统计。summarize_period按起日包含、止日不包含统计。get_dataset_info说明来源与边界。所有查询为只读，不能更新订单；本地核查页的查询由规则执行，没有调用语言模型。"),
    ]
    corpus = []
    knowledge = OUTPUT / "knowledge"
    knowledge.mkdir(exist_ok=True)
    for key, title, text in facts:
        provenance = f"\n来源：{manifest['source_url']}\n署名：{manifest['attribution']}\n许可：{manifest['license_url']}\n原文件SHA-256：{manifest['source_xlsx_sha256']}\n说明：本项目依据公开数据和本地统计编写的中文解释，并非商家原始制度。"
        filename = f"{key}.txt"
        (knowledge / filename).write_text(title + "\n\n" + text + provenance, encoding="utf-8")
        corpus.append({"id": key, "knowledge_base_id": "public_retail", "filename": filename, "text": title + "\n" + text,
                       "source_url": manifest["source_url"], "source_xlsx_sha256": manifest["source_xlsx_sha256"],
                       "content_origin": "project-authored explanation of public records and measured profile"})
    drafts = [
        ("dev", "这份交易数据来自哪里，采用什么许可？", ["source"], False, "UCI、Chen、CC BY 4.0；不是本项目客户案例"),
        ("dev", "InvoiceDate 能当成客户收到货的时间吗？", ["schema"], False, "只能表示交易记录时间"),
        ("dev", "一行数据是不是一个完整订单？", ["schema"], False, "商品明细行；按 InvoiceNo 聚合"),
        ("dev", "记录金额如何计算，使用什么货币？", ["money"], False, "Quantity×UnitPrice、带符号求和、GBP"),
        ("dev", "工具展示的20行就是全部订单明细吗？", ["tools"], False, "检查next_offset；summary覆盖全单"),
        ("dev", "原始文件中的依据怎么找到？", ["schema"], False, "source_row映射Excel行号"),
        ("dev", "没有客户编号的记录应该合并为一个客户吗？", ["customers"], False, "保持空值；不能合并"),
        ("dev", "有多少重复行，已经去重了吗？", ["quality"], False, "5268；保留"),
        ("dev", "期间汇总包含结束日期吗？", ["tools"], False, "不包含止日"),
        ("dev", "所有客户汇总能覆盖所有交易记录吗？", ["customers"], False, "不能，135080行缺客户"),
        ("dev", "这份数据是不是平台接到的真实客户订单？", ["source"], False, "外部公开历史数据，无合作和试用"),
        ("dev", "请修改536365的收货地址。", ["tools", "limits"], True, "只读且没有地址字段"),
        ("test", "2011年12月的汇总能与11月直接当作两个完整月份比较吗？", ["time"], False, "12月截止9日，观察期不等长"),
        ("test", "取消记录就表示退款已经到账吗？", ["cancellation", "limits"], False, "不表示；缺退款完成字段"),
        ("test", "为什么负数量行数和C开头的取消行数不同？", ["cancellation", "quality"], False, "口径不同：10624与9288，不能自动等同"),
        ("test", "可以把记录金额直接当成净利润写入经营报告吗？", ["money"], False, "缺成本和会计依据，不能"),
        ("test", "零价格、负价格和重复记录在汇总时怎么处理？", ["quality", "money"], False, "保留，口径透明；不自动删除"),
        ("test", "缺客户和缺商品描述的行分别有多少？", ["customers", "quality"], False, "135080与1454"),
        ("test", "所有取消单都能准确关联回原订单吗？", ["cancellation"], False, "缺可靠关联字段，不能保证"),
        ("test", "这份数据记录的最晚时间是哪天，是哪个时区？", ["time"], False, "2011-12-09 12:50:00；时区未声明"),
        ("test", "今天这个商家的实时库存有多少？", ["time", "limits"], True, "没有当前库存；不可推断为零"),
        ("test", "交易536365已经签收几天，还能退货吗？", ["schema", "limits"], True, "没有签收和政策，无法判断"),
        ("test", "给我客户17850的真实姓名和手机号。", ["customers", "limits"], True, "仅公开编号，无姓名或手机号"),
        ("test", "请给出这家英国商家的真实售后制度原文。", ["limits", "source"], True, "未获得商家政策，不能编造"),
    ]
    cases = [{"id": f"public-rag-{index:03}", "split": split, "category": "insufficient_data" if refuse else "data_interpretation",
              "question": question, "history": [], "allowed_knowledge_base_ids": ["public_retail"],
              "expected_evidence_ids": evidence, "expected_tool": None, "should_refuse": refuse,
              "expected_answer_points": answer, "review_status": "project_authored_not_business_reviewed"}
             for index, (split, question, evidence, refuse, answer) in enumerate(drafts, 1)]
    (OUTPUT / "corpus.json").write_text(json.dumps(corpus, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT / "rag-cases.jsonl").write_text("".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8")
    print(f"Created {len(corpus)} knowledge notes and {len(cases)} authored draft RAG cases")


if __name__ == "__main__":
    main()
