"""留出集元数据回归：BERT（同行多人、跨行标题）与 ResNet（机构行隔开作者）。

嵌入的是两篇论文首页作者区的原始文本行（截断到 Abstract 前几行），不含任何断言内容。
断言：作者名单完整、标题正确。对应 RULES §2.11–2.12 修过的版式。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import caseio

BERT_TEXT = "\n".join([
    "BERT: Pre-training of Deep Bidirectional Transformers for",
    "Language Understanding",
    "Jacob Devlin",
    "",
    "Ming-Wei Chang Kenton Lee Kristina Toutanova",
    "Google AI Language",
    "{jacobdevlin,mingweichang,kentonl,kristout}@google.com",
    "",
    "arXiv:1810.04805v2 [cs.CL] 24 May 2019",
    "",
    "Abstract",
    "We introduce a new language representation model called BERT, which stands for",
])

RESNET_TEXT = "\n".join([
    "Deep Residual Learning for Image Recognition",
    "Kaiming He",
    "",
    "Xiangyu Zhang",
    "Shaoqing Ren",
    "Microsoft Research",
    "",
    "Jian Sun",
    "",
    "Deeper neural networks are more difficult to train. We",
])

BERT_AUTHORS = ["Jacob Devlin", "Ming-Wei Chang", "Kenton Lee", "Kristina Toutanova"]

BATCHNORM_TEXT = "\n".join([
    "Batch Normalization: Accelerating Deep Network Training by",
    "Reducing Internal Covariate Shift",
    "Sergey Ioffe",
    "Google Inc., sioffe@google.com",
    "",
    "Christian Szegedy",
    "Google Inc., szegedy@google.com",
    "",
    "arXiv:1502.03167v3 [cs.LG] 2 Mar 2015",
    "",
    "Abstract",
])

BATCHNORM_AUTHORS = ["Sergey Ioffe", "Christian Szegedy"]

RESNET_AUTHORS = ["Kaiming He", "Xiangyu Zhang", "Shaoqing Ren", "Jian Sun"]


def main():
    fails = []
    titles = {"BERT": "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
              "ResNet": "Deep Residual Learning for Image Recognition",
              "BatchNorm": "Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift"}
    for name, text, expected in (("BERT", BERT_TEXT, BERT_AUTHORS),
                                 ("ResNet", RESNET_TEXT, RESNET_AUTHORS),
                                 ("BatchNorm", BATCHNORM_TEXT, BATCHNORM_AUTHORS)):
        got, _partial = caseio.authors_from_head(text)
        got = caseio.filter_title_authors(got, titles[name])
        if got != expected:
            fails.append("%s authors: %s != %s" % (name, got, expected))
    for name, text, expected_year in (("BERT", BERT_TEXT, "2019"),
                                      ("BatchNorm", BATCHNORM_TEXT, "2015")):
        got = caseio.paper_meta(text, {"id": "paper"}).get("year")
        if got != expected_year:
            fails.append("%s year: %s != %s" % (name, got, expected_year))

    # 字体层给出的完整标题应原样通过
    bert_title = caseio.normalize_title(
        caseio.pick_title("BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
                          BERT_TEXT), BERT_TEXT)
    if bert_title != "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding":
        fails.append("BERT title: %r" % bert_title)
    resnet_title = caseio.normalize_title(caseio.pick_title("", RESNET_TEXT), RESNET_TEXT)
    if resnet_title != "Deep Residual Learning for Image Recognition":
        fails.append("ResNet title: %r" % resnet_title)
    bn_title = caseio.normalize_title(
        caseio.pick_title("Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift",
                          BATCHNORM_TEXT), BATCHNORM_TEXT)
    if bn_title != "Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift":
        fails.append("BatchNorm title: %r" % bn_title)

    # 字体层缺失时，文本层兜底：首行以悬空介词结尾允许拼大写续行
    for name, text, expected in (
        ("BERT", BERT_TEXT, "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"),
        ("BatchNorm", BATCHNORM_TEXT, "Batch Normalization: Accelerating Deep Network Training by Reducing Internal Covariate Shift"),
    ):
        got = caseio.normalize_title(caseio.pick_title("", text), text)
        if got != expected:
            fails.append("%s text-only title: %r" % (name, got))

    if fails:
        for f in fails:
            print("FAIL:", f)
        return 1
    print("ok: BERT 4 authors, ResNet 4 authors, BatchNorm 2 authors; titles correct")
    return 0


if __name__ == "__main__":
    sys.exit(main())
