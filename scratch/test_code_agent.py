import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from veronica.tools.pc_tools import propose_code_changes, apply_proposed_changes

def main():
    target_file = Path(__file__).resolve().parent / "sample_calculator.py"
    
    # Create sample file with a bug
    sample_code = '''def add(a, b):
    return a + b

def subtract(a, b):
    return a + b  # BUG: should be a - b

def multiply(a, b):
    return a * b
'''
    target_file.write_text(sample_code, encoding="utf-8")
    print(f"Created sample file: {target_file}")
    
    task = "Fix the bug in subtract function on line 5 where it uses + instead of -"
    print(f"Running LangGraph Code Agent with task: {task}")
    
    result = propose_code_changes(task=task, file_path=str(target_file))
    print("\n--- CODE AGENT PROPOSAL RESULT ---")
    print(result.get("summary"))
    
    print("\nApplying proposed changes...")
    apply_res = apply_proposed_changes(file_path=str(target_file))
    print("Apply result:", apply_res)
    
    updated_code = target_file.read_text(encoding="utf-8")
    print("\n--- UPDATED FILE CONTENT ---")
    print(updated_code)
    
    # Clean up test file
    target_file.unlink(missing_ok=True)

if __name__ == "__main__":
    main()
