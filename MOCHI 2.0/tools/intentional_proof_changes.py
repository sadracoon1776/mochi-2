"""Explicit old/new projections for reviewed, narrowly scoped behavior changes.

No prompts are skipped: both historical and candidate full projections must
match the pinned expectations. Any new or missing delta remains a failure.
"""
def _projection(status, answer, evidence):
    return {"operation":"deduction","status":status,"answer":answer,
            "evidence":tuple(evidence),"pattern_path":None}

EXPECTED = {
    "Each vrim is turquoise. Nia is a vrim. What color is Nia?": (
        None, _projection("supported","turquoise",("Each vrim is turquoise","Nia is a vrim","What color is Nia?"))),
    "If every vorn is a banana and this is a vorn, what color is it?": (
        None, _projection("insufficient","",("Every vorn is a banana","This is a vorn"))),
    "If every vorn is a banana and this is a vorn, what fruit is it?": (
        None, _projection("supported","banana",("Every vorn is a banana","This is a vorn"))),
    "If every vorn is a mammal and this is a vorn, what fruit is it?": (
        None, _projection("insufficient","",("Every vorn is a mammal","This is a vorn"))),
    "If every vorn is square and this is a vorn, what shape is it?": (
        None, _projection("supported","square",("Every vorn is square","This is a vorn"))),
    "If every vrim is zork and this is a vrim, what color is it?": (
        _projection("supported","zork",("Every vrim is zork","This is a vrim")),
        _projection("insufficient","",("Every vrim is zork","This is a vrim"))),
}


def verify_differences(diff):
    unexpected, verified = [], []
    for row in diff:
        prompt=row["prompt"]
        if prompt in EXPECTED and (row["baseline"],row["candidate"])==EXPECTED[prompt]:
            verified.append(row)
        else:
            unexpected.append(row)
    missing=set(EXPECTED)-{row["prompt"] for row in verified}
    for prompt in sorted(missing):
        unexpected.append({"prompt":prompt,"error":"Expected exact intentional delta was missing or changed."})
    return unexpected, verified
