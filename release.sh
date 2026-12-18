#!/bin/bash
git checkout main && git merge goto-objet      # ou via une PR
# fixer la version dans front/package.json (ex. 0.1.0), commit
git tag -a v0.1.1 -m "v0.1.1"
git push origin main --tags
bash build.sh     
rm back/fits/capture-*                              # produit back/frontend
zip -r easyastroweb-v0.1.1.zip back -x "back/venv/*" "back/config/*" "*/__pycache__/*" "back/tests/*"
gh release create v0.1.1 easyastroweb-v0.1.1.zip --generate-notes