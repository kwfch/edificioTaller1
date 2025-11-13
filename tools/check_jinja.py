import os
errs=[]
for dirpath,dirs,files in os.walk('app'):
    for f in files:
        if f.endswith('.html'):
            p=os.path.join(dirpath,f)
            try:
                s=open(p,encoding='utf-8').read()
            except Exception as e:
                print('Error reading',p,e)
                continue
            a=s.count('{{')
            b=s.count('}}')
            c=s.count('{%')
            d=s.count('%}')
            if a!=b or c!=d:
                errs.append((p,a,b,c,d))
if not errs:
    print('No mismatched Jinja tag counts found in HTML templates.')
else:
    for p,a,b,c,d in errs:
        print(p, ' {{',a,'}}',b,' {%',c,'%}',d)
