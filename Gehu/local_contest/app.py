from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
import os
import sqlite3
import json
from datetime import datetime
from plag import jplag_light

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-this-in-production'
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Database setup
DATABASE = 'contest.db'

def init_db():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    
    # Participants table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contest_id INTEGER DEFAULT 1,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            student_id TEXT,
            college TEXT,
            phone TEXT,
            registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            total_score INTEGER DEFAULT 0,
            submissions_count INTEGER DEFAULT 0,
            FOREIGN KEY (contest_id) REFERENCES contests (id)
        )
    ''')
    
    # Questions table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            contest_id INTEGER DEFAULT 1,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            difficulty TEXT DEFAULT 'medium',
            points INTEGER DEFAULT 100,
            test_cases TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1,
            FOREIGN KEY (contest_id) REFERENCES contests (id)
        )
    ''')
    
    # Submissions table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            participant_id INTEGER,
            question_id INTEGER,
            filename TEXT NOT NULL,
            score INTEGER DEFAULT 0,
            test_cases_passed INTEGER DEFAULT 0,
            test_cases_total INTEGER DEFAULT 0,
            plagiarism_percentage REAL DEFAULT 0,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (participant_id) REFERENCES participants (id),
            FOREIGN KEY (question_id) REFERENCES questions (id)
        )
    ''')
    
    # Contests table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS contests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            status TEXT DEFAULT 'registration',
            start_time TIMESTAMP,
            end_time TIMESTAMP,
            max_participants INTEGER DEFAULT 100,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1
        )
    ''')
    
    # Contest settings table (for backward compatibility)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS contest_settings (
            id INTEGER PRIMARY KEY,
            contest_name TEXT DEFAULT 'Local Coding Contest',
            contest_status TEXT DEFAULT 'registration',
            start_time TIMESTAMP,
            end_time TIMESTAMP,
            max_participants INTEGER DEFAULT 100,
            current_contest_id INTEGER DEFAULT 1
        )
    ''')
    
    # Add missing columns to existing tables if they don't exist
    try:
        cursor.execute('ALTER TABLE submissions ADD COLUMN test_cases_passed INTEGER DEFAULT 0')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    try:
        cursor.execute('ALTER TABLE submissions ADD COLUMN test_cases_total INTEGER DEFAULT 0')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    try:
        cursor.execute('ALTER TABLE submissions ADD COLUMN plagiarism_percentage REAL DEFAULT 0')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    try:
        cursor.execute('ALTER TABLE participants ADD COLUMN contest_id INTEGER DEFAULT 1')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    try:
        cursor.execute('ALTER TABLE questions ADD COLUMN contest_id INTEGER DEFAULT 1')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    try:
        cursor.execute('ALTER TABLE contest_settings ADD COLUMN current_contest_id INTEGER DEFAULT 1')
    except sqlite3.OperationalError:
        pass  # Column already exists
    
    # Insert default contest
    cursor.execute('''
        INSERT OR IGNORE INTO contests (id, name, description, status)
        VALUES (1, 'Local Coding Contest', 'Default coding contest', 'registration')
    ''')
    
    # Insert default contest settings (after ensuring columns exist)
    cursor.execute('''
        INSERT OR IGNORE INTO contest_settings (id, contest_name, contest_status, current_contest_id)
        VALUES (1, 'Local Coding Contest', 'registration', 1)
    ''')
    
    conn.commit()
    conn.close()

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def get_current_contest_id():
    """Get the current active contest ID"""
    conn = get_db_connection()
    try:
        result = conn.execute('SELECT current_contest_id FROM contest_settings WHERE id = 1').fetchone()
        return result['current_contest_id'] if result else 1
    except Exception:
        return 1
    finally:
        conn.close()

def run_test_case(file_path, test_cases, language):
    """Run test cases against a submission file"""
    import subprocess
    import tempfile
    import os
    import sys
    
    print(f"DEBUG: Testing file: {file_path}")
    print(f"DEBUG: Test cases: {test_cases}")
    print(f"DEBUG: Language: {language}")
    
    if not test_cases or test_cases.strip() == '':
        print("DEBUG: No test cases provided")
        return {'passed': 0, 'total': 1, 'error': 'No test cases provided'}
    
    try:
        # Check if file exists
        if not os.path.exists(file_path):
            print(f"DEBUG: File does not exist: {file_path}")
            return {'passed': 0, 'total': 1, 'error': 'File not found'}
        
        # Read the submission file
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            code = f.read()
        
        print(f"DEBUG: Code length: {len(code)} characters")
        
        # Parse test cases (supports multiple formats)
        test_cases_list = []
        lines = test_cases.strip().split('\n')
        current_input = None
        
        for line in lines:
            line = line.strip()
            # Support both "Input:" and "Input =" formats
            if line.startswith('Input:') or line.startswith('Input ='):
                if line.startswith('Input:'):
                    current_input = line[6:].strip()
                else:  # Input =
                    current_input = line[7:].strip()
                print(f"DEBUG: Found input: {current_input}")
            elif (line.startswith('Output:') or line.startswith('Output =')) and current_input:
                if line.startswith('Output:'):
                    expected_output = line[7:].strip()
                else:  # Output =
                    expected_output = line[8:].strip()
                test_cases_list.append({
                    'input': current_input,
                    'expected': expected_output
                })
                print(f"DEBUG: Found test case - Input: {current_input}, Expected: {expected_output}")
                current_input = None
        
        if not test_cases_list:
            print("DEBUG: No valid test cases parsed")
            return {'passed': 0, 'total': 1, 'error': 'Invalid test case format'}
        
        print(f"DEBUG: Parsed {len(test_cases_list)} test cases")
        
        passed = 0
        total = len(test_cases_list)
        
        # For Python files, we'll create a simple test runner
        if language == 'python' or file_path.endswith('.py'):
            for i, test_case in enumerate(test_cases_list):
                try:
                    print(f"DEBUG: Running test case {i+1}: {test_case}")
                    
                    # Try a simpler approach - just run the file and capture output
                    result = subprocess.run([sys.executable, file_path], 
                                         capture_output=True, text=True, timeout=10)
                    
                    # Get the output
                    output = result.stdout.strip()
                    expected = test_case['expected'].strip()
                    
                    print(f"DEBUG: Test {i+1} - Expected: '{expected}', Got: '{output}'")
                    print(f"DEBUG: Test {i+1} - Match: {output == expected}")
                    
                    if output == expected:
                        passed += 1
                        print(f"DEBUG: Test case {i+1} PASSED")
                    else:
                        print(f"DEBUG: Test case {i+1} FAILED")
                        
                except Exception as e:
                    print(f"DEBUG: Error in test case {i+1}: {str(e)}")
                    continue
        
        print(f"DEBUG: Final result: {passed}/{total} passed")
        return {'passed': passed, 'total': total, 'error': None}
        
    except Exception as e:
        print(f"DEBUG: Exception in run_test_case: {str(e)}")
        return {'passed': 0, 'total': 1, 'error': str(e)}

def run_plagiarism_analysis():
    """Enhanced plagiarism analysis that returns structured results"""
    import os
    import re
    import difflib
    import itertools
    
    def tok_norm(code):
        code = re.sub(r'//.*|/\*[\s\S]*?\*/|#.*', '', code)
        code = re.sub(r'".*?"|\'.*?\'', 'STR', code)
        code = re.sub(r'\b\d+\b', 'NUM', code)
        return code
    
    def sim_score(code1, code2):
        seq = difflib.SequenceMatcher(None, code1, code2)
        return round(seq.ratio() * 100, 2)
    
    # Get all participant folders
    upload_folder = app.config['UPLOAD_FOLDER']
    results = []
    
    print(f"DEBUG: Analyzing plagiarism in folder: {upload_folder}")
    
    # Check if upload folder exists
    if not os.path.exists(upload_folder):
        print(f"DEBUG: Upload folder does not exist: {upload_folder}")
        return results
    
    # Get all participant folders
    try:
        participant_folders = [f for f in os.listdir(upload_folder) 
                             if os.path.isdir(os.path.join(upload_folder, f)) and f.startswith('participant_')]
        print(f"DEBUG: Found {len(participant_folders)} participant folders")
    except Exception as e:
        print(f"DEBUG: Error listing upload folder: {e}")
        return results
    
    # Process each participant's submissions
    for participant_folder in participant_folders:
        participant_path = os.path.join(upload_folder, participant_folder)
        try:
            files = [f for f in os.listdir(participant_path) if f.endswith(('.py', '.cpp', '.java', '.c'))]
            print(f"DEBUG: Found {len(files)} files in {participant_folder}")
            
            if not files:
                continue
                
            processed = {}
            
            # Process files
            for file in files:
                try:
                    file_path = os.path.join(participant_path, file)
                    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                        raw_code = f.read()
                        processed[file] = tok_norm(raw_code)
                except Exception as e:
                    print(f"DEBUG: Error processing {file}: {e}")
                    continue
            
            # Compare with all other participants' files
            for file1, code1 in processed.items():
                max_similarity = 0
                similar_files = []
                
                # Check against all other participant folders
                for other_folder in participant_folders:
                    if other_folder == participant_folder:
                        continue
                        
                    other_path = os.path.join(upload_folder, other_folder)
                    try:
                        other_files = [f for f in os.listdir(other_path) if f.endswith(('.py', '.cpp', '.java', '.c'))]
                        
                        for file2 in other_files:
                            try:
                                file2_path = os.path.join(other_path, file2)
                                with open(file2_path, 'r', encoding='utf-8', errors='ignore') as f:
                                    raw_code2 = f.read()
                                    code2 = tok_norm(raw_code2)
                                    
                                    similarity = sim_score(code1, code2)
                                    if similarity > max_similarity:
                                        max_similarity = similarity
                                        similar_files = [f"{other_folder}/{file2}"]
                                    elif similarity == max_similarity and similarity > 0:
                                        similar_files.append(f"{other_folder}/{file2}")
                            except Exception as e:
                                print(f"DEBUG: Error comparing {file1} with {file2}: {e}")
                                continue
                    except Exception as e:
                        print(f"DEBUG: Error processing other folder {other_folder}: {e}")
                        continue
                
                results.append({
                    'file': file1,
                    'participant_folder': participant_folder,
                    'max_similarity': max_similarity,
                    'similar_files': similar_files
                })
                
        except Exception as e:
            print(f"DEBUG: Error processing participant folder {participant_folder}: {e}")
            continue
    
    print(f"DEBUG: Plagiarism analysis complete. Found {len(results)} files to analyze.")
    return results

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/organizer')
def organizer():
    return render_template('organizer.html')

@app.route('/organizer_dashboard')
def organizer_dashboard():
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    
    # Get contest statistics for current contest only
    total_participants = conn.execute(
        'SELECT COUNT(*) as count FROM participants WHERE contest_id = ?', 
        (current_contest_id,)
    ).fetchone()['count']
    
    total_questions = conn.execute(
        'SELECT COUNT(*) as count FROM questions WHERE is_active = 1 AND contest_id = ?', 
        (current_contest_id,)
    ).fetchone()['count']
    
    total_submissions = conn.execute('''
        SELECT COUNT(*) as count FROM submissions s 
        JOIN questions q ON s.question_id = q.id 
        WHERE q.contest_id = ?
    ''', (current_contest_id,)).fetchone()['count']
    
    # Get recent participants for current contest only
    recent_participants = conn.execute('''
        SELECT name, email, college, registered_at 
        FROM participants 
        WHERE contest_id = ?
        ORDER BY registered_at DESC 
        LIMIT 5
    ''', (current_contest_id,)).fetchall()
    
    # Get all questions for current contest only
    questions = conn.execute('''
        SELECT q.*, COUNT(s.id) as submission_count
        FROM questions q
        LEFT JOIN submissions s ON q.id = s.question_id
        WHERE q.contest_id = ?
        GROUP BY q.id
        ORDER BY q.id
    ''', (current_contest_id,)).fetchall()
    
    # Get contest settings
    contest_settings = conn.execute('SELECT * FROM contest_settings WHERE id = 1').fetchone()
    
    conn.close()
    
    return render_template('organizer_dashboard.html',
                         total_participants=total_participants,
                         total_questions=total_questions,
                         total_submissions=total_submissions,
                         recent_participants=recent_participants,
                         questions=questions,
                         contest_settings=contest_settings)

@app.route('/add_question', methods=['GET', 'POST'])
def add_question():
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        difficulty = request.form['difficulty']
        points = int(request.form['points'])
        test_cases = request.form.get('test_cases', '')
        current_contest_id = get_current_contest_id()
        
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO questions (title, description, difficulty, points, test_cases, contest_id)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (title, description, difficulty, points, test_cases, current_contest_id))
        conn.commit()
        conn.close()
        
        flash('Question added successfully!', 'success')
        return redirect(url_for('organizer_dashboard'))
    
    return render_template('add_question.html')

@app.route('/edit_question/<int:question_id>', methods=['GET', 'POST'])
def edit_question(question_id):
    conn = get_db_connection()
    
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        difficulty = request.form['difficulty']
        points = int(request.form['points'])
        test_cases = request.form.get('test_cases', '')
        is_active = 'is_active' in request.form
        
        conn.execute('''
            UPDATE questions 
            SET title = ?, description = ?, difficulty = ?, points = ?, test_cases = ?, is_active = ?
            WHERE id = ?
        ''', (title, description, difficulty, points, test_cases, is_active, question_id))
        conn.commit()
        conn.close()
        
        flash('Question updated successfully!', 'success')
        return redirect(url_for('organizer_dashboard'))
    
    question = conn.execute('SELECT * FROM questions WHERE id = ?', (question_id,)).fetchone()
    conn.close()
    
    return render_template('edit_question.html', question=question)

@app.route('/delete_question/<int:question_id>')
def delete_question(question_id):
    conn = get_db_connection()
    conn.execute('DELETE FROM questions WHERE id = ?', (question_id,))
    conn.commit()
    conn.close()
    
    flash('Question deleted successfully!', 'success')
    return redirect(url_for('organizer_dashboard'))

@app.route('/contest_settings', methods=['GET', 'POST'])
def contest_settings():
    conn = get_db_connection()
    
    if request.method == 'POST':
        contest_name = request.form['contest_name']
        contest_status = request.form['contest_status']
        max_participants = int(request.form['max_participants'])
        
        conn.execute('''
            UPDATE contest_settings 
            SET contest_name = ?, contest_status = ?, max_participants = ?
            WHERE id = 1
        ''', (contest_name, contest_status, max_participants))
        conn.commit()
        conn.close()
        
        flash('Contest settings updated successfully!', 'success')
        return redirect(url_for('organizer_dashboard'))
    
    settings = conn.execute('SELECT * FROM contest_settings WHERE id = 1').fetchone()
    conn.close()
    
    return render_template('contest_settings.html', settings=settings)

@app.route('/contests')
def contests():
    """List all contests"""
    conn = get_db_connection()
    contests_list = conn.execute('''
        SELECT c.*, 
               COUNT(DISTINCT p.id) as participant_count,
               COUNT(DISTINCT q.id) as question_count,
               COUNT(DISTINCT s.id) as submission_count
        FROM contests c
        LEFT JOIN participants p ON c.id = p.contest_id
        LEFT JOIN questions q ON c.id = q.contest_id
        LEFT JOIN submissions s ON c.id = s.question_id
        GROUP BY c.id
        ORDER BY c.created_at DESC
    ''').fetchall()
    
    current_contest = conn.execute('SELECT current_contest_id FROM contest_settings WHERE id = 1').fetchone()
    conn.close()
    
    return render_template('contests.html', contests=contests_list, current_contest_id=current_contest['current_contest_id'])

@app.route('/create_contest', methods=['GET', 'POST'])
def create_contest():
    """Create a new contest"""
    if request.method == 'POST':
        name = request.form['name']
        description = request.form.get('description', '')
        max_participants = int(request.form.get('max_participants', 100))
        
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO contests (name, description, max_participants)
            VALUES (?, ?, ?)
        ''', (name, description, max_participants))
        contest_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        flash(f'Contest "{name}" created successfully!', 'success')
        return redirect(url_for('contests'))
    
    return render_template('create_contest.html')

@app.route('/switch_contest/<int:contest_id>')
def switch_contest(contest_id):
    """Switch to a different contest"""
    conn = get_db_connection()
    
    # Verify contest exists
    contest = conn.execute('SELECT * FROM contests WHERE id = ?', (contest_id,)).fetchone()
    if not contest:
        flash('Contest not found!', 'error')
        conn.close()
        return redirect(url_for('contests'))
    
    # Update current contest
    conn.execute('''
        UPDATE contest_settings 
        SET current_contest_id = ?, contest_name = ?
        WHERE id = 1
    ''', (contest_id, contest['name']))
    conn.commit()
    conn.close()
    
    flash(f'Switched to contest: {contest["name"]}', 'success')
    return redirect(url_for('organizer_dashboard'))

@app.route('/edit_contest/<int:contest_id>', methods=['GET', 'POST'])
def edit_contest(contest_id):
    """Edit contest details"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        name = request.form['name']
        description = request.form.get('description', '')
        status = request.form['status']
        max_participants = int(request.form.get('max_participants', 100))
        
        conn.execute('''
            UPDATE contests 
            SET name = ?, description = ?, status = ?, max_participants = ?
            WHERE id = ?
        ''', (name, description, status, max_participants, contest_id))
        conn.commit()
        conn.close()
        
        flash('Contest updated successfully!', 'success')
        return redirect(url_for('contests'))
    
    contest = conn.execute('SELECT * FROM contests WHERE id = ?', (contest_id,)).fetchone()
    conn.close()
    
    return render_template('edit_contest.html', contest=contest)

@app.route('/delete_contest/<int:contest_id>')
def delete_contest(contest_id):
    """Delete a contest (soft delete)"""
    conn = get_db_connection()
    
    # Don't allow deleting the current contest
    current_contest = conn.execute('SELECT current_contest_id FROM contest_settings WHERE id = 1').fetchone()
    if current_contest['current_contest_id'] == contest_id:
        flash('Cannot delete the currently active contest!', 'error')
        conn.close()
        return redirect(url_for('contests'))
    
    # Soft delete by setting is_active to 0
    conn.execute('UPDATE contests SET is_active = 0 WHERE id = ?', (contest_id,))
    conn.commit()
    conn.close()
    
    flash('Contest deleted successfully!', 'success')
    return redirect(url_for('contests'))

@app.route('/participant')
def participant():
    return render_template('participant.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        
        conn = get_db_connection()
        participant = conn.execute(
            'SELECT * FROM participants WHERE email = ?', (email,)
        ).fetchone()
        conn.close()
        
        if participant:
            # Set session for the participant
            session['participant_id'] = participant['id']
            session['participant_name'] = participant['name']
            session['participant_email'] = participant['email']
            
            flash(f'Welcome back, {participant["name"]}!', 'success')
            return redirect(url_for('participant_dashboard'))
        else:
            flash('Email not found. Please register first.', 'error')
    
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        student_id = request.form.get('student_id', '')
        college = request.form.get('college', '')
        phone = request.form.get('phone', '')
        current_contest_id = get_current_contest_id()
        
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO participants (name, email, student_id, college, phone, contest_id)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (name, email, student_id, college, phone, current_contest_id))
            conn.commit()
            
            # Set session for the participant
            session['participant_id'] = cursor.lastrowid
            session['participant_name'] = name
            session['participant_email'] = email
            
            flash('Registration successful! Welcome to the contest.', 'success')
            return redirect(url_for('participant_dashboard'))
        except sqlite3.IntegrityError:
            flash('Email already registered! Please use a different email.', 'error')
        finally:
            conn.close()
    
    return render_template('register.html')

@app.route('/participant_dashboard')
def participant_dashboard():
    if 'participant_id' not in session:
        flash('Please register first to access the dashboard.', 'error')
        return redirect(url_for('register'))
    
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    
    participant = conn.execute(
        'SELECT * FROM participants WHERE id = ?', 
        (session['participant_id'],)
    ).fetchone()
    
    questions = conn.execute(
        'SELECT * FROM questions WHERE is_active = 1 AND contest_id = ? ORDER BY id',
        (current_contest_id,)
    ).fetchall()
    
    submissions = conn.execute('''
        SELECT s.*, q.title as question_title 
        FROM submissions s 
        JOIN questions q ON s.question_id = q.id 
        WHERE s.participant_id = ? AND q.contest_id = ?
        ORDER BY s.submitted_at DESC
    ''', (session['participant_id'], current_contest_id)).fetchall()
    
    conn.close()
    
    return render_template('participant_dashboard.html', 
                         participant=participant, 
                         questions=questions, 
                         submissions=submissions)

@app.route('/leaderboard')
def leaderboard():
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    
    participants = conn.execute('''
        SELECT name, email, college, total_score, submissions_count, registered_at
        FROM participants 
        WHERE contest_id = ?
        ORDER BY total_score DESC, submissions_count ASC, registered_at ASC
    ''', (current_contest_id,)).fetchall()
    conn.close()
    
    return render_template('leaderboard.html', participants=participants)

@app.route('/upload', methods=['GET', 'POST'])
def upload_file():
    if 'participant_id' not in session:
        flash('Please register first to submit code.', 'error')
        return redirect(url_for('register'))
    
    if request.method == 'POST':
        question_id = request.form.get('question_id')
        f = request.files['file']
        
        if not question_id:
            flash('Please select a question.', 'error')
            return redirect(url_for('upload_file'))
        
        # Create participant-specific folder
        participant_folder = os.path.join(app.config['UPLOAD_FOLDER'], f"participant_{session['participant_id']}")
        os.makedirs(participant_folder, exist_ok=True)
        
        filename = f"{question_id}_{f.filename}"
        filepath = os.path.join(participant_folder, filename)
        f.save(filepath)
        
        # Save submission to database
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO submissions (participant_id, question_id, filename)
            VALUES (?, ?, ?)
        ''', (session['participant_id'], question_id, filename))
        
        # Update participant's submission count
        conn.execute('''
            UPDATE participants 
            SET submissions_count = submissions_count + 1 
            WHERE id = ?
        ''', (session['participant_id'],))
        
        conn.commit()
        conn.close()
        
        flash('Code submitted successfully!', 'success')
        return redirect(url_for('participant_dashboard'))
    
    # Get available questions for the form (current contest only)
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    questions = conn.execute(
        'SELECT * FROM questions WHERE is_active = 1 AND contest_id = ? ORDER BY id',
        (current_contest_id,)
    ).fetchall()
    conn.close()
    
    return render_template('upload.html', questions=questions)

@app.route('/upload_success')
def upload_success():
    return "File uploaded successfully!"

@app.route('/results')
def results():
    # run plagiarism check
    jplag_light(app.config['UPLOAD_FOLDER'])
    return "Plagiarism check complete! Check terminal for results."

@app.route('/participant_results')
def participant_results():
    if 'participant_id' not in session:
        flash('Please login first to view your results.', 'error')
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    
    # Get participant's submissions with results (current contest only)
    submissions = conn.execute('''
        SELECT s.*, q.title as question_title, q.points as max_points, q.difficulty
        FROM submissions s 
        JOIN questions q ON s.question_id = q.id 
        WHERE s.participant_id = ? AND q.contest_id = ?
        ORDER BY s.submitted_at DESC
    ''', (session['participant_id'], current_contest_id)).fetchall()
    
    # Get participant info
    participant = conn.execute(
        'SELECT * FROM participants WHERE id = ?', 
        (session['participant_id'],)
    ).fetchone()
    
    conn.close()
    
    return render_template('participant_results.html', 
                         submissions=submissions, 
                         participant=participant)

@app.route('/test_debug')
def test_debug():
    """Debug route to test the scoring system"""
    if 'participant_id' not in session:
        return "Please login first"
    
    conn = get_db_connection()
    
    # Get participant's latest submission
    submission = conn.execute('''
        SELECT s.*, q.title as question_title, q.test_cases
        FROM submissions s 
        JOIN questions q ON s.question_id = q.id 
        WHERE s.participant_id = ? 
        ORDER BY s.submitted_at DESC
        LIMIT 1
    ''', (session['participant_id'],)).fetchone()
    
    if not submission:
        return "No submissions found"
    
    # Get file path
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], 
                           f"participant_{submission['participant_id']}", 
                           submission['filename'])
    
    # Test the scoring system
    language = 'python'
    if submission['filename'].endswith('.cpp'):
        language = 'cpp'
    elif submission['filename'].endswith('.java'):
        language = 'java'
    elif submission['filename'].endswith('.c'):
        language = 'c'
    
    test_result = run_test_case(file_path, submission['test_cases'] or '', language)
    
    conn.close()
    
    return f"""
    <h2>Debug Results</h2>
    <p><strong>File:</strong> {submission['filename']}</p>
    <p><strong>File Path:</strong> {file_path}</p>
    <p><strong>File Exists:</strong> {os.path.exists(file_path)}</p>
    <p><strong>Language:</strong> {language}</p>
    <p><strong>Test Cases:</strong> {submission['test_cases']}</p>
    <p><strong>Test Result:</strong> {test_result}</p>
    <p><strong>Current Score:</strong> {submission['score']}</p>
    <p><strong>Test Cases Passed:</strong> {submission['test_cases_passed']}</p>
    <p><strong>Test Cases Total:</strong> {submission['test_cases_total']}</p>
    <p><strong>Plagiarism %:</strong> {submission['plagiarism_percentage']}</p>
    """

@app.route('/run_plagiarism_check')
def run_plagiarism_check():
    """Enhanced plagiarism check that updates database with results"""
    try:
        # Run plagiarism check and get results
        plagiarism_results = run_plagiarism_analysis()
        
        # Update submission scores based on both correctness and plagiarism
        conn = get_db_connection()
        
        for result in plagiarism_results:
            try:
                # Find submissions by filename
                submission = conn.execute(
                    'SELECT * FROM submissions WHERE filename LIKE ?', 
                    (f'%{result["file"]}%',)
                ).fetchone()
                
                if not submission:
                    print(f"DEBUG: No submission found for file: {result['file']}")
                    continue
                
                # Get the question details for test cases
                question = conn.execute(
                    'SELECT * FROM questions WHERE id = ?', 
                    (submission['question_id'],)
                ).fetchone()
                
                if not question:
                    print(f"DEBUG: No question found for submission: {submission['id']}")
                    continue
                
                # Determine file language
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], 
                                       f"participant_{submission['participant_id']}", 
                                       submission['filename'])
                
                language = 'python'  # Default, can be enhanced
                if submission['filename'].endswith('.cpp'):
                    language = 'cpp'
                elif submission['filename'].endswith('.java'):
                    language = 'java'
                elif submission['filename'].endswith('.c'):
                    language = 'c'
                
                # Run test cases to check correctness
                test_cases = question['test_cases'] if question['test_cases'] else ''
                test_result = run_test_case(file_path, test_cases, language)
                
                # Calculate correctness score (0-100)
                if test_result['total'] > 0:
                    correctness_score = (test_result['passed'] / test_result['total']) * 100
                else:
                    correctness_score = 0  # No test cases provided
                
                # Calculate plagiarism penalty (0-100, where 100 = no penalty)
                plagiarism_percentage = result.get('max_similarity', 0)
                if plagiarism_percentage < 20:  # Less than 20% similarity
                    plagiarism_penalty = 0  # No penalty
                elif plagiarism_percentage < 40:  # 20-40% similarity
                    plagiarism_penalty = 10  # 10% penalty
                elif plagiarism_percentage < 60:  # 40-60% similarity
                    plagiarism_penalty = 25  # 25% penalty
                elif plagiarism_percentage < 80:  # 60-80% similarity
                    plagiarism_penalty = 50  # 50% penalty
                else:  # 80%+ similarity
                    plagiarism_penalty = 100  # 100% penalty (zero score)
                
                # Final score = Correctness * (1 - plagiarism_penalty/100)
                final_score = correctness_score * (1 - plagiarism_penalty / 100)
                final_score = max(0, min(100, final_score))  # Clamp between 0-100
                
                print(f"DEBUG: Submission {submission['id']} - Correctness: {correctness_score}%, Plagiarism: {plagiarism_percentage}%, Final: {final_score}")
                
                # Update submission with detailed results
                conn.execute('''
                    UPDATE submissions 
                    SET score = ?, 
                        test_cases_passed = ?, 
                        test_cases_total = ?,
                        plagiarism_percentage = ?
                    WHERE id = ?
                ''', (final_score, test_result['passed'], test_result['total'], 
                      plagiarism_percentage, submission['id']))
                
                # Update participant's total score
                conn.execute('''
                    UPDATE participants 
                    SET total_score = (
                        SELECT COALESCE(SUM(score), 0) 
                        FROM submissions 
                        WHERE participant_id = ?
                    )
                    WHERE id = ?
                ''', (submission['participant_id'], submission['participant_id']))
                
            except Exception as e:
                print(f"DEBUG: Error processing result {result}: {str(e)}")
                continue
        
        conn.commit()
        conn.close()
        
        flash('Comprehensive evaluation completed! Scores updated based on correctness and originality.', 'success')
        return redirect(url_for('organizer_dashboard'))
        
    except Exception as e:
        flash(f'Error running evaluation: {str(e)}', 'error')
        return redirect(url_for('organizer_dashboard'))

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out successfully.', 'info')
    return redirect(url_for('home'))

@app.route('/api/leaderboard')
def api_leaderboard():
    conn = get_db_connection()
    current_contest_id = get_current_contest_id()
    
    participants = conn.execute('''
        SELECT name, email, college, total_score, submissions_count, registered_at
        FROM participants 
        WHERE contest_id = ?
        ORDER BY total_score DESC, submissions_count ASC, registered_at ASC
    ''', (current_contest_id,)).fetchall()
    conn.close()
    
    return jsonify([dict(row) for row in participants])

if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5000, debug=True)
