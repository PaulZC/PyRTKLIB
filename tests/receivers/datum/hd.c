#include "rtklib.h"
int main(int c,char**v){ if(loaddatump(v[1])) {printf("err\n");return 0;}
 for(int i=0;i<3000;i++){ double la=(34.0+i*0.00071)*D2R, lo=(135.0+i*0.00097)*D2R;
  double p[3]={la,lo,10},q[3]={la,lo,10}; int r1=tokyo2jgd(p), r2=jgd2tokyo(q);
  printf("%d %.17g %.17g %d %.17g %.17g\n",r1,p[0],p[1],r2,q[0],q[1]);}
 return 0;}
