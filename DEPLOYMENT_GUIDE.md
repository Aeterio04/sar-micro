# Deployment Guide

## Push to GitHub

Follow these steps to push your code to the GitHub repository:

### 1. Initialize Git (if not already done)
```bash
git init
```

### 2. Add Remote Repository
```bash
git remote add origin https://github.com/Aeterio04/sar-micro.git
```

If you already have a remote, update it:
```bash
git remote set-url origin https://github.com/Aeterio04/sar-micro.git
```

### 3. Configure Git User (if needed)
```bash
git config user.name "Your Name"
git config user.email "your.email@example.com"
```

### 4. Stage All Files
```bash
git add .
```

### 5. Commit Changes
```bash
git commit -m "Initial commit: 7-agent SAR generator pipeline with ML+LLM hybrid architecture"
```

### 6. Push to GitHub
```bash
# For first push
git push -u origin main

# If main branch doesn't exist, create it
git branch -M main
git push -u origin main
```

### 7. Verify Push
Visit: https://github.com/Aeterio04/sar-micro

## Troubleshooting

### Authentication Issues
If you encounter authentication errors:
```bash
# Use GitHub CLI
gh auth login

# Or use Personal Access Token
# Generate token at: https://github.com/settings/tokens
# Use token as password when prompted
```

### Branch Already Exists
If the branch already exists on remote:
```bash
git pull origin main --rebase
git push origin main
```

### Large Files Warning
If you get warnings about large files:
```bash
# Check file sizes
git ls-files -z | xargs -0 du -h | sort -h -r | head -20

# Remove large files from tracking
git rm --cached path/to/large/file
echo "path/to/large/file" >> .gitignore
git commit -m "Remove large files from tracking"
```

## Post-Push Checklist

- [ ] Verify README.md displays correctly on GitHub
- [ ] Check that .env files are NOT pushed (should be in .gitignore)
- [ ] Verify LICENSE file is visible
- [ ] Test clone: `git clone https://github.com/Aeterio04/sar-micro.git`
- [ ] Add repository description on GitHub
- [ ] Add topics/tags: `python`, `machine-learning`, `aml`, `sar`, `langgraph`, `llm`
- [ ] Enable GitHub Actions (if needed)
- [ ] Set up branch protection rules (optional)

## Next Steps

1. **Add Repository Description** (on GitHub):
   - "7-agent SAR generator with hybrid ML+LLM architecture, 85% cost reduction, GDPR-compliant PII protection"

2. **Add Topics** (on GitHub):
   - python
   - machine-learning
   - anti-money-laundering
   - suspicious-activity-report
   - langgraph
   - langchain
   - llm
   - xgboost
   - compliance
   - fintech

3. **Create GitHub Actions** (optional):
   - CI/CD pipeline for testing
   - Automated model validation
   - Security scanning

4. **Documentation**:
   - Add wiki pages for detailed setup
   - Create issue templates
   - Add contributing guidelines
