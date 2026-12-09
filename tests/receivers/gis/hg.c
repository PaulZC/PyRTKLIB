#include "rtklib.h"
int main(int argc,char**argv){static gis_t g; int i,j,l; for(l=1;l<argc;l++){int r=gis_read(argv[l],&g,l%2); printf("r=%d\n",r);}
 printf("B %.17g %.17g %.17g %.17g\n",g.bound[0],g.bound[1],g.bound[2],g.bound[3]);
 for(l=0;l<2;l++) for(gisd_t*d=g.data[l];d;d=d->next){ if(d->type==1){double*p=((gis_pnt_t*)d->data)->pos;printf("%d P %.17g %.17g %.17g\n",l,p[0],p[1],p[2]);}
  else {gis_poly_t*p=d->data; printf("%d %d %d %.17g %.17g %.17g %.17g",l,d->type,p->npnt,p->bound[0],p->bound[1],p->bound[2],p->bound[3]); for(i=0;i<p->npnt*3;i++)printf(" %.17g",p->pos[i]);printf("\n");}}
 return 0;}
