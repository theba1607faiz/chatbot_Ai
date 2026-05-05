#!/usr/bin/env python
"""
Quick test suite for hallucination prevention system.

Run with: python test_hallucination_prevention.py
"""
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

def test_business_definitions():
    """Test business definitions module."""
    print("\n" + "="*60)
    print("TEST 1: Business Definitions Module")
    print("="*60)
    
    from business_definitions import (
        BUSINESS_GLOSSARY,
        detect_ambiguous_terms,
        is_question_ambiguous,
        get_clarification_prompt,
    )
    
    # Test glossary exists
    assert len(BUSINESS_GLOSSARY) > 0, "Business glossary is empty"
    print(f"✅ Business glossary loaded: {len(BUSINESS_GLOSSARY)} terms")
    
    # Test ambiguity detection
    questions = [
        ("Show best customers", ["best"]),
        ("Active customer count", ["active"]),
        ("Top 5 regions", ["top"]),
        ("Revenue this quarter", []),
    ]
    
    for question, expected_terms in questions:
        detected = detect_ambiguous_terms(question)
        is_ambiguous = is_question_ambiguous(question)
        
        if expected_terms:
            assert len(detected) > 0, f"Should detect ambiguity in: {question}"
            assert is_ambiguous, f"Should mark ambiguous: {question}"
            clarify = get_clarification_prompt(question)
            assert clarify, f"Should have clarification for: {question}"
            print(f"  ✅ '{question}' → detected: {detected}, clarify: {clarify[:50]}...")
        else:
            assert len(detected) == 0, f"Should NOT detect ambiguity in: {question}"
            print(f"  ✅ '{question}' → no ambiguity (correct)")
    
    print("✅ Business definitions tests passed")


def test_sql_validation():
    """Test SQL validation module."""
    print("\n" + "="*60)
    print("TEST 2: SQL Validation Module")
    print("="*60)
    
    from sql_validation import (
        validate_sql_syntax,
        validate_sql_safety,
        extract_referenced_tables,
    )
    
    test_cases = [
        # (sql, should_be_valid, description)
        ("SELECT * FROM deals WHERE stage='Closed Won'", True, "Valid SELECT"),
        ("DELETE FROM invoices", False, "Forbidden DELETE"),
        ("INSERT INTO contacts VALUES (...)", False, "Forbidden INSERT"),
        ("UPDATE companies SET name='X'", False, "Forbidden UPDATE"),
        ("DROP TABLE deals", False, "Forbidden DROP"),
        ("SELECT * FROM nonexistent WHERE x=1", True, "Syntax valid (table check separate)"),
        ("SELECT COUNT(*) FROM deals", True, "Valid aggregation"),
    ]
    
    for sql, should_be_valid, description in test_cases:
        is_valid, error = validate_sql_syntax(sql)
        
        if should_be_valid:
            assert is_valid, f"Should be valid: {description}. Error: {error}"
            print(f"  ✅ {description}: PASSED")
        else:
            assert not is_valid, f"Should be invalid: {description}"
            assert error, f"Should have error message for: {description}"
            print(f"  ✅ {description}: REJECTED ({error[:40]}...)")
    
    # Test table extraction
    sql = "SELECT * FROM deals JOIN invoices ON deals.id = invoices.deal_id"
    tables = extract_referenced_tables(sql)
    assert "deals" in tables, "Should extract 'deals' table"
    assert "invoices" in tables, "Should extract 'invoices' table"
    print(f"  ✅ Table extraction: found {tables}")
    
    print("✅ SQL validation tests passed")


def test_crm_training():
    """Test training layer functions."""
    print("\n" + "="*60)
    print("TEST 3: CRM Training (3-Layer Functions)")
    print("="*60)
    
    from crm_training import (
        _build_glossary_documentation,
        _build_enum_documentation,
    )
    
    glossary_doc = _build_glossary_documentation()
    assert len(glossary_doc) > 100, "Glossary documentation should be substantial"
    assert "revenue" in glossary_doc.lower(), "Should contain 'revenue' definition"
    print(f"✅ Glossary documentation: {len(glossary_doc)} chars, {glossary_doc.count(chr(10))} lines")
    
    enum_doc = _build_enum_documentation()
    assert len(enum_doc) > 50, "Enum documentation should exist"
    print(f"✅ Enum documentation: {len(enum_doc)} chars, {enum_doc.count(chr(10))} lines")
    
    print("✅ CRM training tests passed")


def test_main_integration():
    """Test main.py integration (without running server)."""
    print("\n" + "="*60)
    print("TEST 4: Main Integration")
    print("="*60)
    
    # Just verify imports work
    from main import (
        detect_ambiguous_terms,
        validate_sql_safety,
        ground_answer_in_result,
    )
    
    print("✅ All main.py imports successful")
    
    # Test a simple validation
    is_safe, error = validate_sql_safety("SELECT * FROM deals")
    assert is_safe, f"Valid SQL should pass: {error}"
    print("✅ Main integration working")


def test_rules_file():
    """Test that new rules file exists and has content."""
    print("\n" + "="*60)
    print("TEST 5: CHATBOT_QUERY_RULES.md")
    print("="*60)
    
    from pathlib import Path
    
    rules_path = Path(__file__).parent / "CHATBOT_QUERY_RULES.md"
    assert rules_path.exists(), f"Rules file not found: {rules_path}"
    
    content = rules_path.read_text()
    assert len(content) > 1000, "Rules file should be substantial"
    assert "ambiguous" in content.lower(), "Should mention ambiguous terms"
    assert "ground" in content.lower(), "Should mention grounding"
    assert "invent" in content.lower(), "Should mention not inventing data"
    
    print(f"✅ CHATBOT_QUERY_RULES.md: {len(content)} chars")
    print(f"✅ Contains grounding principles: YES")
    print(f"✅ Contains ambiguity guidance: YES")


def main():
    """Run all tests."""
    print("\n" + "="*60)
    print("HALLUCINATION PREVENTION SYSTEM - TEST SUITE")
    print("="*60)
    
    try:
        test_business_definitions()
        test_sql_validation()
        test_crm_training()
        test_main_integration()
        test_rules_file()
        
        print("\n" + "="*60)
        print("✅ ALL TESTS PASSED")
        print("="*60)
        print("\nNext steps:")
        print("1. Start PostgreSQL: docker-compose up -d")
        print("2. Start backend: python main.py")
        print("3. Start frontend: cd chat-ui && npm run dev")
        print("4. Test via curl:")
        print("   curl 'http://127.0.0.1:8000/chat?q=Show%20best%20customers'")
        print("\nExpected: ambiguous_question error with clarification")
        
        return 0
    
    except Exception as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
