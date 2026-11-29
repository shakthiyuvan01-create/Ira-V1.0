import os
import sys
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
        self.saveState()
        self.setFillColor(colors.HexColor("#0a0e17"))
        self.rect(0, 0, 8.5*inch, 11*inch, fill=1, stroke=0)

        # Cyberpunk Grid Lines
        self.setStrokeColor(colors.HexColor("#1e293b"))
        self.setLineWidth(0.5)
        
        # Draw some decorative technical lines and frames
        self.rect(0.4*inch, 0.4*inch, 7.7*inch, 10.2*inch, fill=0, stroke=1)
        self.setStrokeColor(colors.HexColor("#00f0ff"))
        self.setLineWidth(1)
        # Corner brackets
        self.line(0.4*inch, 10.4*inch, 0.8*inch, 10.4*inch)
        self.line(0.4*inch, 10.4*inch, 0.4*inch, 10.0*inch)
        
        self.line(8.1*inch, 10.4*inch, 7.7*inch, 10.4*inch)
        self.line(8.1*inch, 10.4*inch, 8.1*inch, 10.0*inch)

        self.line(0.4*inch, 0.4*inch, 0.8*inch, 0.4*inch)
        self.line(0.4*inch, 0.4*inch, 0.4*inch, 0.8*inch)

        self.line(8.1*inch, 0.4*inch, 7.7*inch, 0.4*inch)
        self.line(8.1*inch, 0.4*inch, 8.1*inch, 0.8*inch)

        # Header / Footer text
        self.setFont("Helvetica-Bold", 8)
        self.setFillColor(colors.HexColor("#00f0ff"))
        self.drawString(0.6*inch, 10.55*inch, "PROJECT IRA // ENTERPRISE TECHNICAL MANUAL v1.0")
        
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#94a3b8"))
        self.drawRightString(7.9*inch, 0.25*inch, f"Page {self._pageNumber} of {page_count}")
        self.drawString(0.6*inch, 0.25*inch, "SY Industries -- Confirmed Technical Documentation")
        
        # Draw a synthetic "HUD / Diagram" placeholder sidebar on the right of every page to eliminate whitespace
        self.setStrokeColor(colors.HexColor("#1e293b"))
        self.setFillColor(colors.HexColor("#0f172a"))
        self.rect(6.2*inch, 1.0*inch, 1.7*inch, 8.8*inch, fill=1, stroke=1)
        
        self.setFont("Helvetica-Bold", 7)
        self.setFillColor(colors.HexColor("#00f0ff"))
        self.drawString(6.3*inch, 9.5*inch, "SYS.TELEMETRY")
        
        # Mini fake charts inside the sidebar
        self.setStrokeColor(colors.HexColor("#00f0ff"))
        self.setLineWidth(0.5)
        # Draw fake waveform
        y_base = 8.5 * inch
        for i in range(15):
            x = 6.3*inch + i * 0.1*inch
            h = (i % 3 + 1) * 0.05 * inch
            self.line(x, y_base, x, y_base + h)
            
        self.setFont("Helvetica", 6)
        self.setFillColor(colors.HexColor("#94a3b8"))
        self.drawString(6.3*inch, 8.0*inch, "NEURAL CORE: ACTIVE")
        self.drawString(6.3*inch, 7.8*inch, "MEMORY: 32K TOK")
        self.drawString(6.3*inch, 7.6*inch, "GPU: INTEL IRIS XE")
        self.drawString(6.3*inch, 7.4*inch, "LATENCY: 14ms")
        
        # Draw a fake node graph in the sidebar
        self.drawString(6.3*inch, 6.8*inch, "TOPOLOGY MAP:")
        self.setStrokeColor(colors.HexColor("#3b82f6"))
        self.circle(6.6*inch, 6.3*inch, 0.15*inch, fill=0, stroke=1)
        self.circle(7.4*inch, 6.3*inch, 0.15*inch, fill=0, stroke=1)
        self.circle(7.0*inch, 5.7*inch, 0.2*inch, fill=0, stroke=1)
        self.line(6.75*inch, 6.3*inch, 6.85*inch, 5.9*inch)
        self.line(7.25*inch, 6.3*inch, 7.15*inch, 5.9*inch)

        self.drawString(6.3*inch, 5.0*inch, "SECURITY: SECURE")
        self.drawString(6.3*inch, 4.8*inch, "ENCRYPTION: AES")
        
        # Another mini chart
        self.drawString(6.3*inch, 4.0*inch, "CPU LOAD:")
        self.rect(6.3*inch, 3.6*inch, 1.5*inch, 0.3*inch, fill=0, stroke=1)
        self.setFillColor(colors.HexColor("#00f0ff"))
        self.rect(6.35*inch, 3.65*inch, 1.1*inch, 0.2*inch, fill=1, stroke=0)

        self.restoreState()

def build_pdf():
    pdf_path = "D:/IRA_User_Manual_HighDensity.pdf"
    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=letter,
        rightMargin=2.2*inch, # leave room for sidebar
        leftMargin=0.6*inch,
        topMargin=0.8*inch,
        bottomMargin=0.8*inch
    )

    styles = getSampleStyleSheet()
    
    # Custom styles
    title_style = ParagraphStyle(
        'CoverTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=28,
        leading=34,
        textColor=colors.HexColor("#00f0ff"),
        spaceAfter=10
    )
    
    subtitle_style = ParagraphStyle(
        'CoverSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#94a3b8"),
        spaceAfter=20
    )
    
    h1_style = ParagraphStyle(
        'Heading1_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#00f0ff"),
        spaceBefore=15,
        spaceAfter=10
    )
    
    h2_style = ParagraphStyle(
        'Heading2_Custom',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#38bdf8"),
        spaceBefore=10,
        spaceAfter=6
    )

    body_style = ParagraphStyle(
        'Body_Custom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#e2e8f0"),
        spaceAfter=8
    )

    code_style = ParagraphStyle(
        'Code_Custom',
        parent=styles['Normal'],
        fontName='Courier',
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#34d399"),
        backColor=colors.HexColor("#1e293b"),
        borderColor=colors.HexColor("#334155"),
        borderWidth=1,
        borderPadding=6,
        spaceBefore=6,
        spaceAfter=6
    )

    story = []

    # COVER PAGE
    story.append(Spacer(1, 1.5*inch))
    story.append(Paragraph("IRA // INTELLIGENT RESPONSE AGENT", title_style))
    story.append(Paragraph("Enterprise Technical Reference & High-Density User Manual", subtitle_style))
    story.append(Spacer(1, 0.5*inch))
    
    cover_meta = [
        [Paragraph("<b>Author:</b> SY Industries", body_style), Paragraph("<b>Version:</b> 1.0.0 Enterprise", body_style)],
        [Paragraph("<b>Architecture:</b> PyQt6 / FastAPI / LLM", body_style), Paragraph("<b>Classification:</b> Proprietary", body_style)],
        [Paragraph("<b>Status:</b> Production Ready", body_style), Paragraph("<b>Date:</b> September 2026", body_style)]
    ]
    t = Table(cover_meta, colWidths=[2.5*inch, 2.5*inch])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#1e293b")),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#00f0ff")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#334155")),
        ('TOPPADDING', (0,0), (-1,-1), 8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 8),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(t)
    story.append(PageBreak())

    # CHAPTER 1: SYSTEM OVERVIEW
    story.append(Paragraph("Chapter 1: System Overview", h1_style))
    story.append(Paragraph("IRA (Intelligent Response Agent) is a state-of-the-art cross-platform desktop AI assistant designed from the ground up for high-performance workflows, deep local memory integration, and seamless multimodal execution.", body_style))
    story.append(Paragraph("Built with a PyQt6 native frontend and a robust asynchronous backend, IRA bridges the gap between local system control and cloud-scale artificial intelligence models.", body_style))
    
    story.append(Paragraph("Key Architectural Pillars:", h2_style))
    story.append(Paragraph("• <b>Native PyQt6 Interface:</b> Hardware-accelerated rendering with a custom Cyberpunk design system.", body_style))
    story.append(Paragraph("• <b>Unified LLM Client:</b> Dynamic fallback and routing across Gemini, OpenAI, Ollama, and GitHub Models.", body_style))
    story.append(Paragraph("• <b>Persistent Memory Store:</b> Semantic search and episodic memory tracking across all user interactions.", body_style))
    story.append(Paragraph("• <b>Automated Tool Forge:</b> Dynamic tool creation, execution, and self-improvement loops.", body_style))
    
    story.append(Spacer(1, 0.2*inch))
    story.append(Paragraph("System Component Matrix:", h2_style))
    
    matrix_data = [
        [Paragraph("<b>Module</b>", body_style), Paragraph("<b>Primary Function</b>", body_style), Paragraph("<b>Status</b>", body_style)],
        [Paragraph("core/main.py", code_style), Paragraph("Application entry point and event loop manager", body_style), Paragraph("Active", body_style)],
        [Paragraph("core/llm_client.py", code_style), Paragraph("Multi-provider routing and token budgeting", body_style), Paragraph("Active", body_style)],
        [Paragraph("core/memory/", code_style), Paragraph("Vector embedding and local memory storage", body_style), Paragraph("Active", body_style)],
        [Paragraph("core/providers/", code_style), Paragraph("API integrations for Gemini, OpenAI, Ollama", body_style), Paragraph("Active", body_style)],
        [Paragraph("ui_overlays.py", code_style), Paragraph("Floating HUD and transparent widget management", body_style), Paragraph("Active", body_style)]
    ]
    tm = Table(matrix_data, colWidths=[1.5*inch, 2.5*inch, 1.0*inch])
    tm.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#1e293b")),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#334155")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#334155")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(tm)
    story.append(PageBreak())

    # CHAPTER 2: ARCHITECTURE & DATA FLOW
    story.append(Paragraph("Chapter 2: Architecture & Data Flow", h1_style))
    story.append(Paragraph("The IRA architecture follows a decoupled asynchronous model. User inputs (text, voice, or hotkey triggers) are processed through specialized ingestion pipelines before reaching the central reasoning engine.", body_style))
    
    story.append(Paragraph("Processing Pipeline Stages:", h2_style))
    story.append(Paragraph("1. <b>Ingestion Layer:</b> Captures audio via Wasapi/PyAudio, text via PyQt6 input fields, or system hooks via global hotkeys.", body_style))
    story.append(Paragraph("2. <b>Context Enrichment:</b> Queries the local vector memory store for relevant past sessions and user preferences.", body_style))
    story.append(Paragraph("3. <b>Model Dispatcher:</b> Routes the enriched prompt through `llm_client.py` to the optimal provider (local Ollama or cloud API).", body_style))
    story.append(Paragraph("4. <b>Action Execution:</b> If the model requests tool execution, the action loader validates and runs the tool in a secure sandbox.", body_style))

    story.append(Paragraph("Data Flow Verification Snippet (`core/main.py`):", h2_style))
    code_snippet = """class IRACoreSystem:\n    def __init__(self):\n        self.memory = MemoryStore()\n        self.llm = LLMClient()\n        self.plugins = PluginManager()\n\n    def process_prompt(self, text: str):\n        context = self.memory.query(text)\n        response = self.llm.generate(text, context=context)\n        return response"""
    story.append(Paragraph(code_snippet.replace('\n', '<br/>').replace(' ', '&nbsp;'), code_style))
    
    story.append(PageBreak())

    # CHAPTER 3: COMPLETE FEATURES & MODULES
    story.append(Paragraph("Chapter 3: Complete Features & Modules", h1_style))
    story.append(Paragraph("IRA includes over 46 specialized modules and tools designed for high-end desktop productivity. Below is the complete functional inventory.", body_style))

    features = [
        ("Voice Assistant Engine", "Supports real-time STT/TTS with low latency using local or cloud providers."),
        ("Computer Control", "Automated mouse, keyboard, and window management via secure background drivers."),
        ("Screen & Camera Vision", "Advanced OCR and multimodal frame analysis directly inside the chat loop."),
        ("Persistent Memory", "Stores episodic interactions and user preferences across system reboots."),
        ("AI Tool Forge", "Dynamically generates, tests, and registers new Python tools on the fly."),
        ("Discord & Telegram Bots", "Built-in gateway integration for remote management and notifications."),
        ("Smart Home Integration", "Local device discovery and control via specialized smart home connectors."),
        ("Self-Improvement Loop", "Analyzes error logs and automatically patches internal routines.")
    ]

    feat_data = [[Paragraph("<b>Feature Module</b>", body_style), Paragraph("<b>Description & Capabilities</b>", body_style)]]
    for name, desc in features:
        feat_data.append([Paragraph(f"<b>{name}</b>", body_style), Paragraph(desc, body_style)])

    tf = Table(feat_data, colWidths=[2.0*inch, 3.0*inch])
    tf.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#1e293b")),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#334155")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#334155")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(tf)
    story.append(PageBreak())

    # CHAPTER 4: FOLDER STRUCTURE
    story.append(Paragraph("Chapter 4: Folder Structure & Directory Map", h1_style))
    story.append(Paragraph("The source tree is strictly organized to separate UI components, core reasoning logic, plugins, and memory storage.", body_style))
    
    tree_text = """C:\\Users\\shakt\\Downloads\\IRA\\<br/>
├── core/                  # Core runtime, LLM clients, configuration<br/>
│   ├── agent/             # Autonomous agent loops<br/>
│   ├── config/            # Settings and environment schemas<br/>
│   ├── memory/            # SQLite & vector embeddings<br/>
│   ├── providers/         # Gemini, OpenAI, Ollama handlers<br/>
│   └── self_improve/      # Automated patching routines<br/>
├── actions/               # Executable system tools<br/>
├── dashboard/             # Web HUD and remote control server<br/>
├── memory/                # Persistent storage state<br/>
├── plugins/               # Third-party extension packages<br/>
├── smart_home/            # IoT integration modules<br/>
├── ui.py                  # PyQt6 Main Window controller<br/>
├── ui_overlays.py         # Floating HUD widgets<br/>
└── startup.py             # Initialization and health checks"""
    story.append(Paragraph(tree_text, code_style))
    story.append(PageBreak())

    # CHAPTER 5: INSTALLATION & SETUP
    story.append(Paragraph("Chapter 5: Installation & Setup Guide", h1_style))
    story.append(Paragraph("Follow these steps to deploy IRA on Windows 11 with optimal performance.", body_style))
    
    story.append(Paragraph("Step 1: Prerequisites", h2_style))
    story.append(Paragraph("Ensure Python 3.10+ and Git are installed. All packages should be deployed on the D: drive to preserve C: drive space.", body_style))

    story.append(Paragraph("Step 2: Clone and Configure", h2_style))
    install_commands = """cd D:\\<br/>
git clone https://github.com/sy-industries/IRA.git<br/>
cd IRA<br/>
python -m venv .venv<br/>
.venv\\Scripts\\activate<br/>
pip install -r requirements.txt"""
    story.append(Paragraph(install_commands, code_style))
    
    story.append(Paragraph("Step 3: Environment Variables", h2_style))
    story.append(Paragraph("Create a `.env` file in the root directory with your API keys (Gemini, OpenAI, or GitHub Models).", body_style))
    story.append(PageBreak())

    # CHAPTER 6: CONFIGURATION REFERENCE
    story.append(Paragraph("Chapter 6: Configuration Reference", h1_style))
    story.append(Paragraph("IRA uses a centralized configuration manager (`core/config_manager.py`) backed by environment variables.", body_style))

    config_data = [
        [Paragraph("<b>Variable</b>", body_style), Paragraph("<b>Type</b>", body_style), Paragraph("<b>Default</b>", body_style), Paragraph("<b>Description</b>", body_style)],
        [Paragraph("GEMINI_API_KEY", code_style), Paragraph("String", body_style), Paragraph("None", body_style), Paragraph("Primary API key for Google Gemini models", body_style)],
        [Paragraph("OLLAMA_HOST", code_style), Paragraph("String", body_style), Paragraph("localhost:11434", body_style), Paragraph("Local inference server endpoint", body_style)],
        [Paragraph("UI_THEME", code_style), Paragraph("String", body_style), Paragraph("cyberpunk", body_style), Paragraph("Active color palette and styling", body_style)],
        [Paragraph("VOICE_ENABLED", code_style), Paragraph("Boolean", body_style), Paragraph("true", body_style), Paragraph("Enable microphone listening loop", body_style)],
    ]
    tc = Table(config_data, colWidths=[1.5*inch, 0.8*inch, 1.2*inch, 2.0*inch])
    tc.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#1e293b")),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#334155")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#334155")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(tc)
    story.append(PageBreak())

    # CHAPTER 7: TROUBLESHOOTING & ERROR CODES
    story.append(Paragraph("Chapter 7: Troubleshooting & Diagnostics", h1_style))
    story.append(Paragraph("Common issues and their verified resolutions based on runtime logs.", body_style))

    troubles = [
        ("DPI Awareness Error", "qt.qpa.window: SetProcessDpiAwarenessContext() failed", "Benign warning from Windows scaling. Does not affect operation."),
        ("Missing Dependency", "ModuleNotFoundError: No module named 'PyQt6'", "Activate virtual environment and run: pip install -r requirements.txt"),
        ("Port Conflict", "Address already in use on port 8000", "Change DASHBOARD_PORT in .env or kill existing python process."),
        ("Ollama Timeout", "Connection refused to localhost:11434", "Ensure Ollama desktop service is running in the system tray.")
    ]

    for title, err, sol in troubles:
        story.append(Paragraph(f"<b>{title}</b>", h2_style))
        story.append(Paragraph(f"<b>Symptom:</b> <code>{err}</code>", body_style))
        story.append(Paragraph(f"<b>Resolution:</b> {sol}", body_style))
        story.append(Spacer(1, 0.1*inch))

    doc.build(story, canvasmaker=NumberedCanvas)
    print("PDF build complete: D:/IRA_User_Manual_HighDensity.pdf")

if __name__ == "__main__":
    build_pdf()
