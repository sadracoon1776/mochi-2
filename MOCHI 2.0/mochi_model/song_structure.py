"""Read-only count of explicit song section labels, not a music model."""
import re
_SECTION_LABEL = re.compile(r"\[(Verse(?: [1-9])?|Pre-Chorus|Chorus|Bridge|Refrain|Intro|Outro)\]",re.I)
_SECTION_ROLE = {
    "verse":"develops imagery or narrative", "pre-chorus":"can transition toward the hook",
    "chorus":"can concentrate the central recurring idea", "bridge":"can introduce contrast or a different perspective",
    "refrain":"can anchor a recurring phrase", "intro":"introduces the piece", "outro":"closes the piece",
}


def parse_sections(text):
    """Parse explicit labelled sections without inferring or inventing content."""
    if not isinstance(text,str) or not 0<len(text)<=2400:
        return None
    sections=[]
    for raw in text.splitlines():
        line=raw.strip()
        if not line:
            continue
        heading=_SECTION_LABEL.fullmatch(line)
        if heading:
            if len(sections)>=16:
                return None
            label=heading[1]
            role="verse" if label.casefold().startswith("verse") else label.casefold()
            sections.append((label,role,[]))
        elif line.startswith("[") or not sections:
            return None
        else:
            sections[-1][2].append(line)
    if not sections or any(not lines or len(lines)>32 for _,_,lines in sections):
        return None
    return sections


def inspect_structure(text):
    """Count explicitly labelled pasted sections; never infer melody or quote lyrics."""
    sections=parse_sections(text)
    if sections is None:
        return None
    facts=["Section labels and nonempty text lines (read-only):"]
    for label,role,lines in sections:
        facts.append(f"- {label}: {len(lines)} {'line' if len(lines)==1 else 'lines'}; {_SECTION_ROLE[role]}.")
    choruses=[tuple(lines) for _,role,lines in sections if role=="chorus"]
    if len(choruses)>1:
        same=all(lines==choruses[0] for lines in choruses)
        facts.append(f"Chorus recurrence: {len(choruses)} labelled choruses; " +
                     ("identical text." if same else "text differs between recurrences."))
    facts.append("This checks explicit text structure, not melody, rhythm, emotional quality or rhyme. Nothing saved.")
    return "\n".join(facts)
