"""Create a messy demo workspace for SEFS.

Usage:
    python scripts/make_demo_data.py D:\\SEFS_Demo
    python scripts/make_demo_data.py ./workspace --pdf     # also write some files as PDF

File names are intentionally unhelpful (scan_001.txt, notes_final2.txt ...)
so the grouping can only come from the content, never from the names.
"""

from __future__ import annotations

import argparse
from pathlib import Path

DOCS: dict[str, str] = {
    # --- machine learning ---
    "scan_001": """Convolutional neural networks learn spatial filters that detect edges, textures and
shapes. Each convolution layer is followed by a non-linear activation and pooling. Training uses
backpropagation and stochastic gradient descent on labelled images. Overfitting is reduced with
dropout, data augmentation and weight decay. Transfer learning reuses a network pretrained on
ImageNet and fine-tunes the last layers for a new classification task.""",
    "notes_final2": """Gradient descent updates model parameters in the direction that lowers the loss
function. The learning rate controls the step size; too large and training diverges, too small
and it crawls. Adam combines momentum with per-parameter learning rates. Batch normalization keeps
activations stable so deeper neural networks train faster. Always track validation loss to catch
overfitting early.""",
    "draft_v3": """Transformers replaced recurrent networks for most language tasks. Self-attention lets
every token attend to every other token, and multi-head attention learns several relationships at
once. Positional encodings give the model word order. Pretrained transformer models such as BERT are
fine-tuned on downstream tasks like classification and question answering with small labelled
datasets.""",
    # --- web development ---
    "untitled": """React components describe the user interface as a function of state. Hooks such as
useState and useEffect manage local state and side effects. Props flow down from parent to child
components, and lifting state up keeps siblings in sync. A virtual DOM diff decides which parts of
the browser page need to re-render, which keeps large web applications responsive.""",
    "misc_44": """A REST API exposes resources over HTTP using GET, POST, PUT and DELETE. Status codes tell
the client what happened: 200 for success, 201 for created, 404 when a resource is missing and 500
for server errors. FastAPI and Express make it easy to build JSON endpoints, validate request
bodies and generate OpenAPI documentation so the React frontend of the web application knows
exactly what each endpoint returns to the browser.""",
    "doc12": """CSS flexbox and grid handle responsive web layouts. Media queries adapt the page to phone,
tablet and desktop screens. Tailwind CSS provides utility classes so styling lives next to the
markup in React components. Keep the bundle small with code splitting and lazy loading so the
website loads quickly in the browser.""",
    # --- personal finance ---
    "scan_007": """An emergency fund should cover three to six months of expenses and sit in a savings
account you can reach quickly. Pay off high interest credit card debt before investing. A monthly
budget splits income into needs, wants and savings. Automating a transfer to savings on payday
makes saving money a habit instead of a decision.""",
    "notes_old": """Index funds track a market index such as the Nifty 50 or S&P 500 at very low cost.
Diversification across stocks and bonds reduces portfolio risk. A systematic investment plan
invests a fixed amount every month, which averages out the purchase price. Compound interest
rewards investors who start early and stay invested for many years.""",
    "file_final": """Income tax planning starts with knowing your tax slab and the deductions you can
claim. Contributions to retirement accounts and insurance premiums can lower taxable income. Keep
receipts and salary slips organised before filing the return. Capital gains on stocks and mutual
funds are taxed differently depending on how long the investment was held.""",
    # --- cooking ---
    "scan_013": """For a fluffy biryani, soak basmati rice for thirty minutes and parboil it with whole
spices. Marinate the chicken in yogurt, ginger garlic paste, chilli powder and garam masala. Layer
rice over the masala, add fried onions, saffron milk and mint, then cook on low heat with the lid
sealed so the steam finishes the rice.""",
    "random": """Sourdough bread needs an active starter fed with flour and water. Mix the dough, rest it
for autolyse, then add salt and perform stretch and folds every half hour. Bulk fermentation takes
several hours at room temperature. Shape the loaf, proof it overnight in the fridge and bake it in
a hot dutch oven for a crisp crust. Like any good recipe, weigh the flour, water and salt before
you start to cook.""",
    "notes_x": """A quick tomato pasta sauce starts with olive oil, sliced garlic and chilli flakes in a
pan. Add crushed tomatoes, a pinch of salt and simmer for fifteen minutes. Toss the cooked pasta in
the sauce with a splash of pasta water and finish with fresh basil and grated parmesan cheese.
Season to taste before serving.""",
    # --- career ---
    "scan_021": """A strong resume opens with a short summary and lists experience with measurable
impact: reduced page load time by 40 percent, led a team of four. Keep it to one page for
internships and early career roles. Tailor the skills section to the job description and put
projects with GitHub links near the top for software engineering applications.""",
    "doc_new": """Prepare for technical interviews by practising data structures and algorithms problems
every day. Explain your approach before coding, discuss time and space complexity, and test with
edge cases. For behavioural interview questions describe the situation, the task, the action you
took and the result. Research the company, reread your resume and prepare questions for the
interviewer before the job interview.""",
    "temp2": """When negotiating a job offer, compare the full compensation including base salary,
bonus, stock and benefits. Ask the recruiter for time to consider the offer and respond
professionally. Referrals from employees greatly improve the chance of an interview call, so
maintain your LinkedIn profile, keep your resume updated and network with engineers at
companies where you would like a job interview.""",
    # --- astronomy ---
    "scan_030": """Black holes form when massive stars collapse at the end of their lives. The event
horizon marks the boundary beyond which not even light can escape. Accretion disks of hot gas
orbiting the black hole glow in X-rays. In 2019 the Event Horizon Telescope captured the first
image of the shadow of the supermassive black hole at the centre of the galaxy M87, a result
that astronomers had waited decades for.""",
    "notes_space": """Astronomers find exoplanets around distant stars when a planet passes in front of
its star and dims the starlight slightly, or when the star wobbles as the planet orbits it. The
James Webb Space Telescope studies exoplanet atmospheres in infrared light from across the galaxy.
Planets in the habitable zone of their stars could hold liquid water on their surface.""",
    "x_final": """The Big Bang theory describes the universe expanding from a hot dense state about 13.8
billion years ago. The cosmic microwave background is leftover radiation from that early
universe. Galaxies are moving away from each other, and the expansion of the universe is
accelerating because of dark energy. Dark matter holds galaxies and their stars together through
gravity, and astronomers map it with space telescopes.""",
}

PDF_NAMES = {"scan_001", "scan_007", "scan_021", "scan_030"}


def write_pdf(path: Path, text: str) -> None:
    try:
        import pymupdf as fitz
    except ImportError:  # older PyMuPDF
        import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_textbox(fitz.Rect(50, 50, 545, 790), " ".join(text.split()), fontsize=11)
    doc.save(path)
    doc.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("target", type=Path)
    ap.add_argument("--pdf", action="store_true", help="write some documents as PDF")
    args = ap.parse_args()
    args.target.mkdir(parents=True, exist_ok=True)
    for name, text in DOCS.items():
        if args.pdf and name in PDF_NAMES:
            write_pdf(args.target / f"{name}.pdf", text)
        else:
            (args.target / f"{name}.txt").write_text(text, encoding="utf-8")
    print(f"wrote {len(DOCS)} documents to {args.target.resolve()}")


if __name__ == "__main__":
    main()
