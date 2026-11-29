const express = require('express');
const cors = require('cors');

const app = express();
const PORT = 4000;

app.use(cors());
app.use(express.json());

const notes = [];

app.get('/health', (req, res) => res.json({ ok: true }));

app.get('/api/notes', (req, res) => res.json(notes));

app.post('/api/notes', (req, res) => {
  const note = { id: notes.length + 1, text: String(req.body.text || '') };
  notes.push(note);
  res.status(201).json(note);
});

app.listen(PORT, '0.0.0.0', () => {
  console.log(`notes-api listening on ${PORT}`);
});
