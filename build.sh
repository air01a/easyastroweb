cd front
npm run build
rm ../back/frontend/* -rf
cp -r dist/* ../back/frontend/
cd ..
