import json
import logging
import os
import requests
import tempfile
from pathlib import Path
from typing import Any, List, Dict

try:
    from docx import Document
except ImportError:
    pass

try:
    import openpyxl
except ImportError:
    pass

try:
    from pptx import Presentation
    from pptx.util import Inches, Pt
except ImportError:
    pass

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# -- Word --
@tool
def read_word_doc(file_path: str) -> dict[str, Any]:
    """Read the text content of a Microsoft Word (.docx) file."""
    try:
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            return {"error": f"File not found: {path}"}
        
        doc = Document(str(path))
        full_text = []
        for para in doc.paragraphs:
            full_text.append(para.text)
            
        content = "\n".join(full_text)
        return {"status": "success", "content": content}
    except Exception as e:
        logger.exception("read_word_doc failed")
        return {"error": str(e)}

@tool
def create_word_doc(file_path: str, content: str) -> dict[str, Any]:
    """Create a new Microsoft Word (.docx) file with text content."""
    try:
        path = Path(file_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        
        doc = Document()
        for line in content.split('\n'):
            doc.add_paragraph(line)
        doc.save(str(path))
        return {"status": "success", "summary": f"Created Word document at {path}"}
    except Exception as e:
        logger.exception("create_word_doc failed")
        return {"error": str(e)}

# -- Excel --
@tool
def read_excel(file_path: str, sheet_name: str = None) -> dict[str, Any]:
    """Read data from an Excel (.xlsx) file and return it as CSV-formatted text."""
    try:
        path = Path(file_path).expanduser().resolve()
        if not path.exists():
            return {"error": f"File not found: {path}"}
            
        wb = openpyxl.load_workbook(str(path), data_only=True)
        if sheet_name and sheet_name in wb.sheetnames:
            sheet = wb[sheet_name]
        else:
            sheet = wb.active
            
        data = []
        for row in sheet.iter_rows(values_only=True):
            # Convert row to string representation, handling None
            row_str = [str(cell) if cell is not None else "" for cell in row]
            if any(row_str): # Only add non-empty rows
                data.append(row_str)
                
        # Format as a simple CSV-like text for the LLM
        output = "\n".join([", ".join(r) for r in data])
        
        return {"status": "success", "sheet": sheet.title, "content": output}
    except Exception as e:
        logger.exception("read_excel failed")
        return {"error": str(e)}

@tool
def write_excel(file_path: str, data_csv: str, sheet_name: str = "Sheet1") -> dict[str, Any]:
    """Create a new Excel (.xlsx) file from comma-separated (CSV) data."""
    try:
        path = Path(file_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_name
        
        for line in data_csv.strip().split('\n'):
            row = [cell.strip() for cell in line.split(',')]
            ws.append(row)
            
        wb.save(str(path))
        return {"status": "success", "summary": f"Created Excel file at {path}"}
    except Exception as e:
        logger.exception("write_excel failed")
        return {"error": str(e)}

# -- PowerPoint --
def _download_image(url: str) -> str:
    """Download image to temp file and return path."""
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        r = requests.get(url, headers=headers, stream=True, timeout=10)
        r.raise_for_status()
        
        ext = ".jpg"
        if "png" in url.lower(): ext = ".png"
        
        fd, temp_path = tempfile.mkstemp(suffix=ext)
        with os.fdopen(fd, 'wb') as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
        return temp_path
    except Exception as e:
        logger.error(f"Failed to download image {url}: {e}")
        return None

@tool
def create_presentation(file_path: str, slides_json: str) -> dict[str, Any]:
    """
    Create a beautiful PowerPoint (.pptx) presentation. Provide the slides content as a JSON array of objects.
    Each object must have 'title' (string), 'content' (string with newlines for bullets). Optionally include 'image_url' (string, full URL to a relevant image if needed for that slide).
    """
    try:
        path = Path(file_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        
        prs = Presentation()
        slides_data = json.loads(slides_json)
        
        for slide_data in slides_data:
            img_url = slide_data.get("image_url")
            img_path = None
            if img_url:
                img_path = _download_image(img_url)
                
            if img_path:
                # Title Only layout is usually index 5
                slide_layout = prs.slide_layouts[5] 
                slide = prs.slides.add_slide(slide_layout)
                
                title = slide.shapes.title
                if title:
                    title.text = slide_data.get("title", "")
                    
                # Add picture below title on the left
                try:
                    left = Inches(0.5)
                    top = Inches(1.5)
                    height = Inches(5)
                    slide.shapes.add_picture(img_path, left, top, height=height)
                except Exception as e:
                    logger.error(f"Failed to insert image: {e}")
                    
                # Add content box on the right
                left_tx = Inches(5.5)
                top_tx = Inches(1.5)
                width_tx = Inches(4)
                height_tx = Inches(5)
                txBox = slide.shapes.add_textbox(left_tx, top_tx, width_tx, height_tx)
                tf = txBox.text_frame
                tf.word_wrap = True
                
                # Split content into paragraphs
                content_text = slide_data.get("content", "")
                for idx, line in enumerate(content_text.split('\n')):
                    if idx == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()
                    p.text = line.strip()
                
                try:
                    os.unlink(img_path) # Cleanup
                except OSError:
                    pass
            else:
                # Standard Bullet layout (Layout 1)
                slide_layout = prs.slide_layouts[1]
                slide = prs.slides.add_slide(slide_layout)
                
                title = slide.shapes.title
                content_shape = slide.shapes.placeholders[1]
                
                if title:
                    title.text = slide_data.get("title", "")
                    
                tf = content_shape.text_frame
                content_text = slide_data.get("content", "")
                
                for idx, line in enumerate(content_text.split('\n')):
                    if idx == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()
                    p.text = line.strip()
                
        prs.save(str(path))
        return {"status": "success", "summary": f"Created PowerPoint presentation with {len(slides_data)} slides at {path}"}
    except Exception as e:
        logger.exception("create_presentation failed")
        return {"error": str(e)}

OFFICE_LANGCHAIN_TOOLS = [
    read_word_doc,
    create_word_doc,
    read_excel,
    write_excel,
    create_presentation
]

def get_office_tools() -> list[dict]:
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(OFFICE_LANGCHAIN_TOOLS)

def execute_office_function(name: str, args: dict) -> dict[str, Any]:
    for t in OFFICE_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown Office function: {name}"}
