#include "rtklib.h"
int main(int argc,char**argv){
 static tle_t t; int i,k; double rs[6]; gtime_t tt;
 tle_read(argv[1],&t); if(argc>2&&argv[2][0]!='-') tle_name_read(argv[2],&t);
 printf("n=%d\n",t.n);
 for(i=0;i<t.n;i++){tled_t*d=t.data+i;printf("%s|%s|%s|%c|%s|%ld %.9f|%.17g %.17g %.17g %d %d|%.17g %.17g %.17g %.17g %.17g %.17g %d\n",d->name,d->alias,d->satno,d->satclass,d->desig,(long)d->epoch.time,d->epoch.sec,d->ndot,d->nddot,d->bstar,d->etype,d->eleno,d->inc,d->OMG,d->ecc,d->omg,d->M,d->n,d->rev);}
 double ep[6]={2020,12,1,0,0,0};
 for(k=0;k<6;k++){ tt=timeadd(epoch2time(ep),k*3600.0*7.3);
  for(i=0;i<t.n;i++){tled_t*d=t.data+i; if(tle_pos(tt,d->name,"","",&t,NULL,rs)) printf("P %d %s %.17g %.17g %.17g %.17g %.17g %.17g\n",k,d->name,rs[0],rs[1],rs[2],rs[3],rs[4],rs[5]);
   if(tle_pos(tt,"",d->satno,"",&t,NULL,rs)) printf("Q %d %s %.17g %.17g %.17g\n",k,d->satno,rs[0],rs[1],rs[2]);}}
 return 0;}
