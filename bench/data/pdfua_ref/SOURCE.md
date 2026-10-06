# PDF/UA-1 Reference Suite (PDF Association), version 1.1

Nine PDFs tagged by accessibility experts, used as ground truth: `bench.gold_from_tags` turns their tags into
`*.gold.json`. Legible's extractor never reads tags, so we score the structure it rebuilds against them.

License: CC BY 4.0 (PDF Association). The PDFs are not committed; download them from the veraPDF
regression-tests mirror:

    for f in PDFUA-Ref-2-01_Magazine-danish PDFUA-Ref-2-02_Invoice PDFUA-Ref-2-03_AcademicAbstract \
             PDFUA-Ref-2-04_Presentation PDFUA-Ref-2-05_BookChapter-german PDFUA-Ref-2-06_Brochure \
             PDFUA-Ref-2-07_FormalDocument PDFUA-Ref-2-08_BookChapter PDFUA-Ref-2-10_Form; do
      curl -sfL "https://raw.githubusercontent.com/veraPDF/veraPDF-regression-tests/integration/WCAG_2_2/1.7/$f.pdf" -o "$f.pdf"
    done
