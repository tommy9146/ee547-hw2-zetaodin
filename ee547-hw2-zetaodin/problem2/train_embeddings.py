#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EE547 HW2 - Problem 2: Text Embedding Training with Autoencoders
Usage:
    python train_embeddings.py <input_papers.json> <output_dir> [--epochs 50] [--batch_size 32] [--hidden_dim 128] [--embedding_dim 64] [--vocab_size 5000] [--lr 1e-3]
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from collections import Counter
from typing import List, Dict, Tuple

import torch
import torch.nn as nn
import torch.optim as optim

# ---------- Text preprocessing ----------
def clean_text(text: str) -> List[str]:
    # lowercase, keep spaces, remove non-letters, split, drop short words (<2)
    if not isinstance(text, str):
        return []
    t = text.lower()
    t = re.sub(r'[^a-z\s]', ' ', t)
    words = [w for w in t.split() if len(w) >= 2]
    return words

def build_vocab(abstracts: List[str], vocab_size: int = 5000) -> Tuple[Dict[str,int], Dict[int,str], Counter, int]:
    counter = Counter()
    total_words = 0
    for abs_text in abstracts:
        toks = clean_text(abs_text)
        counter.update(toks)
        total_words += len(toks)
    # reserve 0 for <UNK>
    most_common = counter.most_common(max(0, vocab_size - 1))
    vocab_to_idx = {"<UNK>": 0}
    for i, (w, _) in enumerate(most_common, start=1):
        vocab_to_idx[w] = i
    idx_to_vocab = {i: w for w, i in vocab_to_idx.items()}
    return vocab_to_idx, idx_to_vocab, counter, total_words

def bow_vector(tokens: List[str], vocab_to_idx: Dict[str,int], vocab_size: int) -> torch.Tensor:
    # Binary bag-of-words (for BCE)
    vec = torch.zeros(vocab_size, dtype=torch.float32)
    for tok in tokens:
        idx = vocab_to_idx.get(tok, 0)
        vec[idx] = 1.0
    return vec

# ---------- Model ----------
class TextAutoencoder(nn.Module):
    def __init__(self, vocab_size: int, hidden_dim: int, embedding_dim: int):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Linear(vocab_size, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, embedding_dim)
        )
        self.decoder = nn.Sequential(
            nn.Linear(embedding_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, vocab_size),
            nn.Sigmoid()
        )
    def forward(self, x):
        z = self.encoder(x)
        recon = self.decoder(z)
        return recon, z

def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())

# ---------- Data ----------
def load_abstracts(papers_path: str):
    with open(papers_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("Input JSON must be a list of paper dicts")
    return data

# ---------- Train / Infer ----------
def train(model, data_tensors, epochs, batch_size, lr, device):
    model.to(device)
    criterion = nn.BCELoss()
    optimizer = optim.Adam(model.parameters(), lr=lr)
    losses = []
    N = len(data_tensors)
    for epoch in range(1, epochs + 1):
        model.train()
        perm = torch.randperm(N)
        epoch_loss = 0.0
        for i in range(0, N, batch_size):
            idx = perm[i:i + batch_size]
            batch = torch.stack([data_tensors[j] for j in idx]).to(device)
            optimizer.zero_grad()
            recon, _ = model(batch)
            loss = criterion(recon, batch)
            loss.backward()
            optimizer.step()
            epoch_loss += loss.item() * batch.size(0)
        epoch_loss /= N
        losses.append(epoch_loss)
        print(f"Epoch {epoch}/{epochs}, Loss: {epoch_loss:.4f}", flush=True)
    return losses

def infer_embeddings(model, data_tensors, device):
    model.eval()
    with torch.no_grad():
        X = torch.stack(data_tensors).to(device)
        recon, z = model(X)
        criterion = nn.BCELoss(reduction='none')
        losses = criterion(recon, X).mean(dim=1).cpu()
        return z.cpu(), losses

# ---------- Main ----------
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input_papers", type=str)
    parser.add_argument("output_dir", type=str)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch_size", type=int, default=32)
    parser.add_argument("--hidden_dim", type=int, default=128)  # keep params < 2M at vocab=5000
    parser.add_argument("--embedding_dim", type=int, default=64)
    parser.add_argument("--vocab_size", type=int, default=5000)
    parser.add_argument("--lr", type=float, default=1e-3)
    args = parser.parse_args()

    print(f"Loading abstracts from {args.input_papers}...")
    papers = load_abstracts(args.input_papers)
    abstracts, paper_ids = [], []
    for p in papers:
        abs_text = p.get("abstract") or ""
        if not isinstance(abs_text, str):
            abs_text = ""
        abstracts.append(abs_text)
        paper_ids.append(p.get("arxiv_id") or "")

    print(f"Found {len(abstracts)} abstracts")
    print("Building vocabulary...")
    vocab_to_idx, idx_to_vocab, vocab_counter, total_words = build_vocab(abstracts, vocab_size=args.vocab_size)
    vocab_size = len(vocab_to_idx)
    print(f"Vocabulary size: {vocab_size} words")

    data_tensors = []
    for abs_text in abstracts:
        toks = clean_text(abs_text)
        vec = bow_vector(toks, vocab_to_idx, vocab_size)
        data_tensors.append(vec)

    hidden_dim = args.hidden_dim
    embedding_dim = args.embedding_dim
    model = TextAutoencoder(vocab_size=vocab_size, hidden_dim=hidden_dim, embedding_dim=embedding_dim)
    total_params = count_parameters(model)
    print(f"Model architecture: {vocab_size} → {hidden_dim} → {embedding_dim} → {hidden_dim} → {vocab_size}")
    print(f"Total parameters: {total_params:,d}")
    if total_params >= 2_000_000:
        print("ERROR: Parameter budget exceeded (>= 2,000,000).", file=sys.stderr)
        sys.exit(2)
    else:
        print("Parameter budget check: UNDER 2,000,000 ✔")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Training autoencoder...")
    start = datetime.now(timezone.utc)
    losses = train(model, data_tensors, epochs=args.epochs, batch_size=args.batch_size, lr=args.lr, device=device)
    end = datetime.now(timezone.utc)
    print(f"Training complete in {(end-start).total_seconds():.1f} seconds")

    embeddings, recon_losses = infer_embeddings(model, data_tensors, device=device)

    os.makedirs(args.output_dir, exist_ok=True)
    # Save model.pth
    torch.save({
        'model_state_dict': model.state_dict(),
        'vocab_to_idx': vocab_to_idx,
        'model_config': {
            'vocab_size': vocab_size,
            'hidden_dim': hidden_dim,
            'embedding_dim': embedding_dim
        }
    }, os.path.join(args.output_dir, 'model.pth'))

    # Save embeddings.json
    emb_list = []
    for pid, vec, loss in zip(paper_ids, embeddings, recon_losses):
        emb_list.append({
            "arxiv_id": pid,
            "embedding": [float(x) for x in vec.tolist()],
            "reconstruction_loss": float(loss.item())
        })
    with open(os.path.join(args.output_dir, 'embeddings.json'), 'w', encoding='utf-8') as f:
        json.dump(emb_list, f, ensure_ascii=False, indent=2)

    # Save vocabulary.json
    idx_to_vocab_json = {str(i): w for w, i in vocab_to_idx.items()}
    vocab_json = {
        "vocab_to_idx": vocab_to_idx,
        "idx_to_vocab": idx_to_vocab_json,
        "vocab_size": vocab_size,
        "total_words": int(total_words)
    }
    with open(os.path.join(args.output_dir, 'vocabulary.json'), 'w', encoding='utf-8') as f:
        json.dump(vocab_json, f, ensure_ascii=False, indent=2)

    # Save training_log.json
    with open(os.path.join(args.output_dir, 'training_log.json'), 'w', encoding='utf-8') as f:
        json.dump({
            "start_time": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_time": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "epochs": args.epochs,
            "final_loss": float(losses[-1]) if losses else None,
            "total_parameters": int(total_params),
            "papers_processed": len(papers),
            "embedding_dimension": int(embedding_dim)
        }, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()