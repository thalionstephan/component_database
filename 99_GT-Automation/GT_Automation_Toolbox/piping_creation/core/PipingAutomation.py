import os
import sys
import pandas as pd
import numpy as np
import tkinter as tk
from tkinter import filedialog, simpledialog
import time
import math
import re
import yaml
# from gtisoft.core.application import Application

#%% Availibility
"""
This script checks for parts availability in custom library (.gto)
When some .gtsub needs to be fetched from file folder, it will also check and collect their path
"""
from copy import deepcopy


#%% GT-Automation
class PipingAutomation:
    def __init__(self, select_file=None):
        # select_file(title) -> path; default is the Tk dialog (SelectValve).
        if select_file is not None:
            self.select_file = select_file
        self.initialize_gt_environment()
        self.initialize_variable()
        
    def initialize_gt_environment(self):
        """Initialize GT-SUITE environment and documents"""
        from toolbox.gt_session import load_gt_api
        Application = load_gt_api()
        self.app = Application.get_instance(25125)
        self.UNITS = self.app.gtt.units
        self.UNIT_CATEGORIES = self.app.gtt.unit_categories
        
    def initialize_variable(self):
        """Initialize constant values and patterns"""
        self.GeneralFlowName = ['FlowSplitGeneral', 'FlowSplitTRight', 'PipeRound', 'MiterBend']
        self.InitOptionLib = [
            'Init_AnodeOffgas', 'Init_BurnerOffgas', 'Init_CathodeOffgas', 
            'Init_Condesate', 'Init_CW-EL', 'Init_CW-HT', 'Init_CW-LT', 
            'Init_LNG', 'Init_N2', 'Init_PW', 'Init_REF', 'Init_SeloxAir'
        ]
        # SolidWorks exporter writes str(round(x, 2)), e.g. "D=37.2 L=125.5"
        # (BuildGTModelFromSolidWorks.py); a comma decimal is tolerated.
        self.dia_pattern = re.compile(r'\bD=(\d+(?:[.,]\d+)?)(?![\w.,])')
        self.len_pattern = re.compile(r'\bL=(\d+(?:[.,]\d+)?)(?![\w.,])')
        self.h_space, self.v_space = 100, 250
        self.dis_x, self.dis_y = 100, 200
        self.PORT = 1
        self.Node_no = 1001
        self.tsplit_counter = 1
        self.tpiece_counter = 1
        """Initialize state variables"""
        self.object_list, self.part_list, self.port_list = [], [], []
        self.Tpart_list, self.Xpart_list = [], []
        self.sheet_port, self.sheet_Tpart, self.sheet_Xpart = {}, {}, {}
        self.sensor_list, self.valve_list, self.valve_PDM = [], [], []
        self.Tpiece_space, self.Tpiece_description = [], []
        self.Xsplit_space, self.Xsplit_description = [], []
        self.Tsplit, self.Tmerge =  {'part':[], 'ref':[]}, {'part':[], 'ref':[]}
        self.Xcell_discription = {'part':[], 'ref':[]}
        self.tpiece_index = []
        self.part_no = 0
        self.skip_comp = ['003.020.0177', '003.020.0178', '003.020.0155', '003.020.0154', 
                          '003.020.0182']

    def choose_file(self, file_extension):
        """Open file dialog for file selection"""
        root = tk.Tk()
        root.withdraw()
        top = tk.Toplevel(root)
        top.title("Select a file")
        filetypes = [("Specified File", f"*{file_extension}")]
        file_path = filedialog.askopenfilename(parent=top, filetypes=filetypes)
        root.destroy()
        return file_path

    def get_user_input(self, message):
        """Get text input from user"""
        root = tk.Tk()
        root.withdraw()
        user_input = simpledialog.askstring("Input", message)
        root.destroy()
        return user_input

    def get_user_choice(self, prompt, options):
        """Get user choice from numbered options"""
        root = tk.Tk()
        root.withdraw()

        options_text = "\n".join(f"{i}. {option}" for i, option in enumerate(options, 1))
        prompt_with_options = f"{prompt}\n\n{options_text}\n\nEnter the number corresponding to your choice:"

        user_input = simpledialog.askstring("Input", prompt_with_options)

        if user_input:
            try:
                selected_index = int(user_input) - 1
                if 0 <= selected_index < len(options):
                    return options[selected_index]
                else:
                    print("Invalid selection. Please enter a valid number.")
                    return self.get_user_choice(prompt, options)
            except ValueError:
                print("Invalid input. Please enter a valid number.")
                return self.get_user_choice(prompt, options)
        return None

    def FindLibraryObject(self, part_name):
        for flow_name in self.GeneralFlowName:
            found_object = self.CompLib.objects.find_objects(flow_name,part_name)
            if found_object:
                # print(part_temp)
                part_temp = self.CompLib.objects.get_object(found_object[-1].template_name, found_object[-1].object_name)
                break
                # copy_object = CompLib.objects.create_object_copy(part_temp)
        return part_temp
    
    def FindModelObject(self, part_name):
        
        for ii in self.GeneralFlowName:
            part_temp = self.doc.objects.find_objects(ii ,part_name)
            if part_temp:
                # print(part_temp)
                pipe_temp = self.doc.objects.get_object(ii ,part_name)
                break
        return pipe_temp
    
    def CopyInitState(self, StateName):
        # StateObject = 'FluidInitialState'
        StateTemp = self.FluidLib.objects.get_object('FluidInitialState', StateName)

        return StateTemp
    
    def RenamePart(self): 
        """Rename parts with prefix"""
        for part in self.part_list:
            part.part_name = f"{self.prefix}_{part.part_name}"
                
        # Rename objects
        for flow_type in ['FlowSplitGeneral', 'FlowSplitTRight', 'PipeRound', 'SubAssemblyExternal', 'SubAssExternalConn']:
            objects = self.doc.objects.find_objects(flow_type)
            for obj in objects:
                obj.object_name = f"{self.prefix}_{obj.object_name}"
    
    def AddSensor(self, sensor_name, Node_no, pipe_part, port_no, x, y):
        y = y - self.v_space + 75
        temp_Node = self.doc.parts.create_part('SignalNode','def', location_x=x, location_y=y)
        if sensor_name[0:2] == 'PT':
            pipe_link = 1
        elif sensor_name[0:2] == 'TT':
            pipe_link = 32
        elif sensor_name[0:2] == 'FT':
            pipe_link = 3
        elif sensor_name[0:2] == 'MT':
            pipe_link = 42
        elif sensor_name[0:2] == 'PI':
            pipe_link = 1
        link = self.doc.links.create_link(pipe_part.part_name, pipe_link, None, 
                                          temp_Node.part_name, None, None)
        temp_sensor = link[0].end_part_name  #get sensor name 
        sensor_map = self.doc.parts.find_parts('SensorConn','def',temp_sensor)
        sensor_map[0].part_name = sensor_name
        #connect to the port
        sensor_dis = 'Sensor_' + sensor_name
        sensor_port = self.doc.parts.create_part('SubAssExternalConn', 'SubConn', sensor_dis, 
                                                 location_x=x+self.h_space, location_y=y)
        self.doc.links.create_link(temp_Node.part_name, None, None, 
                                   sensor_port.part_name, None, None)
        sensor_port.attribute_override_values['PORT#'].set_value(str(self.PORT))
        sensor_port.attribute_override_values['DESC'].set_value(sensor_dis)
        return temp_Node, sensor_map[0]
    
    def OrificPosition(self, StartPart, EndPart,link):
        orific_name = link[0].end_part_name
        orific_map = self.doc.parts.find_parts('OrificeConn','def',orific_name)
        orific_map[0].set_location(EndPart.location_x-10, StartPart.location_y-10)
        return 
    
    def ChooseGTSUB(NameofGTSUB):
        root = tk.Tk()
        root.withdraw()
        top = tk.Toplevel(root) # Create a Toplevel window for file selection
        top.title(f"{NameofGTSUB} Select a .gtsub file")
        file_path = filedialog.askopenfilename(parent=top,filetypes=[("GTSUB and GTC files", "*.*")])
        root.destroy() # Destroy the Toplevel window
        return file_path
    
    def SaveLocation():
        root = tk.Tk()
        root.withdraw()
        top = tk.Toplevel(root) # Create a Toplevel window for file selection
        top.title(f"Select a folder to save the file")
        file_path = filedialog.askdirectory(parent=top)
        root.destroy() # Destroy the Toplevel window
        return file_path
    
    def select_file(self, title):
        """Default file selector: the Tk dialog. Replaceable per instance."""
        return self.SelectValve(title)

    def _require_file_path(self, pdm):
        """Return pdm['file_path'], asking select_file when empty; raise when
        nothing was selected. Stores the result in pdm['file_path']."""
        name = pdm.get('pdm', '')
        path = pdm.get('file_path', '')
        if not path:
            path = self.select_file(name)
        if not path:
            raise ValueError(f"No GTC/GTSUB file selected for PDM '{name}' "
                             f"(pnid '{pdm.get('pnid_name', '')}'); nothing was created.")
        pdm['file_path'] = path
        return path

    def SelectValve(self, PDM):
        root = tk.Tk()
        root.withdraw()
        top = tk.Toplevel(root) # Create a Toplevel window for file selection
        top.title(f"{PDM}")
        ValveLocation = filedialog.askopenfilename(parent=top, filetypes=[("All files", "*.gtc*")])
        root.destroy() # Destroy the Toplevel window
        return ValveLocation
    
    def ValveSignalConnection(self, Valve, SingnalPort, name, Port):
        X = Valve.location_x
        Y = round(Valve.location_y - self.v_space*2/3)
        SignalNode = self.doc.parts.create_part('SignalNode','def', str(SingnalPort), location_x=X, location_y=Y)
        valveport = self.ValvePort(SignalNode, name, Port)
        self.doc.links.create_link(valveport.part_name, None, None, SignalNode.part_name, None, None)
        self.doc.links.create_link(SignalNode.part_name, None, None, Valve.part_name, None, None)
        return valveport
    
    def ValvePort(self, sig_node, name, Port):
        X = sig_node.location_x - self.h_space
        Y = sig_node.location_y
        discription = 'Control_' + name
        port = self.doc.parts.create_part('SubAssExternalConn', 'SubConn', discription, location_x=X, location_y=Y)
        port.attribute_override_values['DESC'].set_value(discription)
        port.attribute_override_values['PORT#'].set_value(str(Port))
        return port
    
    def CreatePort(self, name, Port, X, Y):
        port = self.doc.parts.create_part('SubAssExternalConn', 'SubConn', name, location_x=X, location_y=Y)
        port.attribute_override_values['DESC'].set_value(name)
        port.attribute_override_values['PORT#'].set_value(str(Port))
        return port
    
    def CreateExtSubAss(self, name, Path, X, Y):
        GTSUB = self.doc.parts.create_part('SubAssemblyExternal', name, name ,location_x=X, location_y=Y)
        GTSUB.attribute_values['SBASFILE'].set_value(f"<{Path}>")
        return GTSUB
    
    def CreateGTC(self, comp_struc, Previous_part, X, Y):
        # # to avoid name confilct
        pnid_name = comp_struc.get('pnid_name','')
        name = comp_struc.get('pdm')
        Path = comp_struc.get('file_path')
        if pnid_name == name:
            pnid_name = pnid_name + '-1'
        
        GTC = self.doc.parts.create_part('SubAssemblyExternal', name, pnid_name ,location_x=X, location_y=Y)
        GTC.attribute_values['SBASFILE'].set_value(f"<{Path}>")
        GTC.attribute_values['SHOWASSEMBLY'].set_value(['on'])
        return GTC
    
    def CreateComponent(self, comp_struc, previous_part, X, Y):
        PDM_no = comp_struc.get('pdm')
        std_list = []
        std_list = [k.object_name for k in self.part_list]
        if PDM_no in std_list: 
            # print('do not copy the object but get the part')
            copy_object = self.FindModelObject(PDM_no)
        else:
            object_copied_lib = self.FindLibraryObject(PDM_no)
            copy_object = self.doc.objects.create_object_copy(object_copied_lib)
                
            copy_object.attribute_values['PTCini'].set_value(self.init_choice)
        temp_part = self.doc.parts.create_part(copy_object.template_name, copy_object.object_name, location_x=X, location_y=Y)
        # print(PDM_no,"is placed on map")
        return temp_part
    
    def CheckPreviousPart(self):
        previous_part = self.part_list[-1]
        x = previous_part.location_x + self.h_space
        y = previous_part.location_y
        return x, y, previous_part
    
    def DiameterLength(self, text, pdm=''):
        where = f"PDM '{pdm}'" if pdm else "straight pipe"
        if not isinstance(text, str):
            raise ValueError(f"{where}: dimension is missing; expected 'D=<mm> L=<mm>', got {text!r}")
        values = []
        for key, pattern in (('D', self.dia_pattern), ('L', self.len_pattern)):
            match = pattern.search(text)
            if not match:
                raise ValueError(f"{where}: '{key}=<number>' missing or not a number in dimension {text!r}")
            values.append(float(match.group(1).replace(',', '.')))
        return values[0], values[1]
    
    def CreateStraightPipe(self, comp_struc, Previous_part, x, y):
        text = comp_struc.get('dimension')
        PDM_no = comp_struc.get('pdm')
        [D,L] = self.DiameterLength(text, PDM_no)
        copy_object = self.CompLib.objects.get_object('PipeRound','PlainPipe')
        copy_object = self.doc.objects.create_object(copy_object.template_name, copy_object.object_name)
        copy_object.object_name = PDM_no
        copy_object.attribute_values['PTCini'].set_value(self.init_choice)
        copy_object.attribute_values['D1'].set_value(str(D), self.UNITS['mm'])
        copy_object.attribute_values['PIPEL'].set_value(str(L), self.UNITS['mm'])
        copy_object.attribute_values['DXP'].set_value(str(L), self.UNITS['mm'])
        copy_object.attribute_values['ADIABATIC'].is_radio_on = True
        
        part_in_model = self.doc.parts.create_part(copy_object.template_name, copy_object.object_name, location_x=x, location_y=y)
        # print(PDM_no,"is placed on map")
        return part_in_model
    
    def ElevationActivated(self, comp_struc):
        temp_part = self.part_list[-1]
        height = comp_struc.get('elevation')
        if temp_part.template_name == 'FlowSplitGeneral':
            check_val = temp_part.attribute_values['ACCELF'].is_checkbox_on
            if check_val == False:
                temp_part.attribute_values['ACCELF'].is_checkbox_on = True
                temp_part.attribute_values['ACCELF'].set_value('on')
                temp_part.attribute_values['ACCELF'].set_value('9.81', self.UNITS['m/s^2'])
            else:
                temp_part.attribute_values['ACCELF'].set_value('9.81', self.UNITS['m/s^2'])
        elif temp_part.template_name == 'FlowSplitTRight':
            check_val = temp_part.attribute_values['ACCELF'].is_checkbox_on
            if check_val == False:
                temp_part.attribute_values['ACCELF'].is_checkbox_on = True
                temp_part.attribute_values['ACCELF'].set_value('on')
                temp_part.attribute_values['ACCELF'].set_value('9.81', self.UNITS['m/s^2'])
        elif temp_part.object_name == 'MiterBend':
            print(f"{self.doc_template_type} Type elevation is not allowed to be entred")
            return
        elif temp_part.template_name == 'PipeRound':
            # check for the second part of the object
            if height is None:
                height = 0
            comp_name = temp_part.part_name
            if not comp_name.endswith('-1'):
                temp_part.attribute_override_values['ELEV'].set_value(str(height), self.UNITS['mm'])
            else:
                temp_part.attribute_values['SHOWPOSMOT'].set_value('on')
                temp_part.attribute_values['ELEV'].is_radio_on = True
                temp_part.attribute_values['ELEV'].set_value(str(height), self.UNITS['mm'])
        return
    
    def connection_info(self):
        '''This function will provide the diameter info for the connecting parts '''
        if len(self.part_list)>2:
            part_one = self.part_list[-2]
            part_two = self.part_list[-1]
        
        
            for i, part in enumerate([part_one, part_two]):
                match part.template_name:
                    case 'FlowSplitGeneral':
                        dia = part.attribute_values['PORT#'][0]
                        
                    case 'FlowSplitTRight':
                        dia = part.attribute_values['DIA'][0]
                        
                    case 'PipeRound':
                        dia = part.attribute_values['D1'][0]
                        
                    case 'SubAssemblyExternal':
                        # fetch the data either from inside gtc or gtsub or from the connection name
                        # print(part.template_name)
                        dia = 'SubAss'
                        
                    case 'SubAssExternalConn':
                        # there is no dia data available
                        # print(part.template_name)
                        dia = 'port'
                        
                    case _:
                        print('nothing caught')
                        dia = 0
                            
                if i == 0:
                    part_one_dia = dia
                elif i == 1:
                    part_two_dia = dia
                    
            print(f"{part_one_dia} --> {part_two_dia}")
                
    
    def run_automation(self):
        """Main method to execute the piping automation workflow"""
        yaml_file = self.choose_file('.yaml')
        with open(yaml_file, 'r') as file:
            yaml_data = yaml.safe_load(file)

        self.prefix = self.get_user_input('Please type the abbreviation of the sub-system (e.g.- BO, CO, MeOH)')
        self.init_choice = self.get_user_choice("Select an option:", self.InitOptionLib)
        print("Initial Fluid State is -", self.init_choice)
        
        # Load libraries and documents
        self.load_libraries_and_documents()
        
        # Process YAML data
        self.process_yaml_data(yaml_data)
        
        # Post-processing
        self.RenamePart()
        self.save_results()

    def load_libraries_and_documents(self):
        """Load required GT libraries and documents"""
        GTMmodel = r"D:\03_GT\05_GT-Automation\Piping Automation\PipingAutomation.gtsub"
        GTPipingLib = r"D:\component-database\PipingComponentLibrary.gto"
        FluidPropertyLib = r"D:\component-database\FluidProperties.gto"
        
        self.doc = self.app.documents.open_document(GTMmodel)
        self.CompLib = self.app.documents.open_document(GTPipingLib)
        self.FluidLib = self.app.documents.open_document(FluidPropertyLib)

    def process_yaml_data(self, yaml_data):
        """Process each entry in the YAML data"""
        for cell, component in enumerate(yaml_data):
            
            ref = component.get('ref', '')
            pdm = component.get('pdm')
            port = component.get('port')
            comp_type = component.get('type', '')
            elevation = component.get('elevation')
            sensor_1 = component.get('sensor_1')
            connect_to = component.get('connect_to')
            connect_from = component.get('connect_from')

            # Skip iteration if all are empty or None
            if not any([ref, pdm, port, comp_type, elevation, sensor_1]):
                continue

            # skipped components
            if pdm in self.skip_comp:
                continue
       
            # id, port, port_descr, pdm, type,
            if port:
                if 'inlet' in port.lower():
                    # inlet, outlet & cap will be handled by one def
                    self.handle_inlet_port(component, cell)
                      
            # for split with t-piece
            if connect_from:
                if 'split' in connect_from:
                    self.handle_split(component)
                    
            match comp_type:
            
                case 't_split':
                    self.handle_tsplit_part(component)

                case 't_merge':
                    self.handle_tmerge_part(component)
                    
                case 'std':
                    self.handle_std(component)
                    
                case 'straight_pipe':
                    self.handle_straight_pipe(component)
                    
                case 'from_local':
                    self.handle_local(component)
                    
                case 'from_component':
                    self.handle_component(component)
                    
                case _:
                    print('this will be excluded from model')
                    continue
            
            # for merging with t-piece
            if connect_to:
                if connect_to and connect_from:
                    continue
                if 'merge' in connect_to:
                    self.handle_merge(component)
                    
            if elevation:
                self.ElevationActivated(component)
                
            if elevation is None and comp_type in ('std', 'straight_pipe','t_piece'):
                self.ElevationActivated(component)
                
            if sensor_1:
                self.handle_sensor(component)
                
            # id, port, port_descr, pdm, type,
            if port:
                if 'outlet' in port.lower() and 'from_component' in comp_type and '.tk.' in component.get('pnid_name').lower():
                    continue
                if 'outlet' in port.lower():
                    self.handle_outlet_port(component)
                    
                elif 'cap' in component.get('port').lower():
                    self.handle_cap(component)
                    
            self.connection_info()
                
    def handle_merge(self, pdm):
        '''Handle the smerge 'ref'  info for the next component'''
        connect_to = pdm.get('connect_to')
        tcell_index = self.Tmerge['ref'].index(connect_to)
        connect_to_part = self.Tmerge['part'][tcell_index]
        link = self.handle_link(self.part_list[-1], connect_to_part)
        self.OrificPosition(self.part_list[-1], connect_to_part, link)
        
    def handle_split(self, pdm):
        '''Handle the split 'ref'  info for the next component'''
        connect_from = pdm.get('connect_from')
        tcell_index = self.Tsplit['ref'].index(connect_from)
        connect_from_part = self.Tsplit['part'][tcell_index]
        x = connect_from_part.location_x 
        y = connect_from_part.location_y + self.v_space - 30
        return x, y, connect_from_part
                
    def handle_merge_split(self, pdm):
        '''Handle the split and merge (special case)'''
        connect_from = pdm.get('connect_from')
        connect_to = pdm.get('connect_to')
        comp_1_index = self.Tsplit['ref'].index(connect_from)
        connect_from_part = self.Tsplit['part'][comp_1_index]
        comp_2_index = self.Tmerge['ref'].index(connect_to)
        connect_to_part = self.Tmerge['part'][comp_2_index]
        
        link = self.handle_link(self.part_list[-1], connect_from_part)
        self.OrificPosition(self.part_list[-1], connect_from_part, link)
        
        link = self.handle_link(connect_to_part, self.part_list[-1])
        self.OrificPosition(connect_to_part, self.part_list[-1], link)
        
    def handle_tsplit_part(self, pdm):
        connect_from = pdm.get('connect_from')
        if connect_from:
            x, y, previous_part = self.handle_split(pdm)
        else:
            x, y, previous_part = self.CheckPreviousPart()
        ref_text = pdm.get('ref', '').lower()
        temp_part = self.CreateComponent(pdm, previous_part, x, y)
        self.Tsplit['part'].append(temp_part)
        self.Tsplit['ref'].append(ref_text)
        self.part_list.append(temp_part)
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])
            
    def handle_tmerge_part(self, pdm):
        x, y, previous_part = self.CheckPreviousPart()
        ref_text = pdm.get('ref', '').lower()
        temp_part = self.CreateComponent(pdm, previous_part, x, y)
        self.Tmerge['part'].append(temp_part)
        self.Tmerge['ref'].append(ref_text)
        self.part_list.append(temp_part)
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])    
            
    def handle_inlet_port(self, pdm, cell_index):
        """Handle inlet component creation"""
            
        port_description = pdm.get('port_descr', '')
        if not port_description:
            raise ValueError('Description of Inlet port is required')
        
        if cell_index == 0: # for the first port of the gtsub
            x, y = self.dis_x, self.dis_y
        else: # for the rest of the ports
            x = min([part.location_x for part in self.part_list])
            y = max([part.location_y for part in self.part_list]) + round(self.PORT + self.v_space)
            
        inlet_port = self.CreatePort(port_description, self.PORT, x, y)
        self.port_list.append(inlet_port)
        self.part_list.append(inlet_port)
        self.PORT += 1
        # inlet port link doesn't come in handle_inlet
          
    def handle_outlet_port(self, pdm):    
        port_description = pdm.get('port_descr', '')
        if not port_description:
            raise ValueError('Description of Inlet port is required')
        x, y, previous_part = self.CheckPreviousPart()
        outlet_port = self.CreatePort(port_description, self.PORT, x, y)
        self.port_list.append(outlet_port)
        self.part_list.append(outlet_port)
        self.PORT += 1
        self.handle_link(previous_part, self.part_list[-1])
        
    def handle_link(self, start_part, end_part):
        attempt_params = [
        (start_part.part_name, None, None, end_part.part_name, None, None),
        (start_part.part_name, None, 'Flow Connections', end_part.part_name, None, None),
        (start_part.part_name, None, None, end_part.part_name, None, 'Flow Connections'),
        (start_part.part_name, None, None, end_part.part_name, 1, 'Flow Connections'),
        (start_part.part_name, None, None, end_part.part_name, 1, 'Main')
        ]

        for params in attempt_params:
            try:
                link = self.doc.links.create_link(*params)
                break
            except:
                continue
        else:
            # creata orifice at half way
            x = start_part.location_x + round(0.5*self.h_space)
            y = start_part.location_y
            temp_orifice = self.doc.parts.create_part('OrificeConn','def', location_x=x, location_y=y)
            link_1 = self.doc.links.create_link(start_part.part_name, None, None, 
                                        temp_orifice.part_name, None, None)
            link_2 = self.doc.links.create_link(temp_orifice.part_name, None, None, 
                                        end_part.part_name, None, None)
            # raise Exception("All link creation attempts failed")
            link = link_2
        print(f"{start_part.part_name} ⮕ {end_part.part_name}")
        return link        
        
    def handle_local(self, pdm):
        connect_from = pdm.get('connect_from')
        if connect_from:
            x, y, previous_part = self.handle_split(pdm)
        else:
            x, y, previous_part = self.CheckPreviousPart()
        PDM_gtsub = pdm.get('pdm', '')
        gtsub_file_path = self._require_file_path(pdm)
        ExtSub = self.CreateExtSubAss(PDM_gtsub, gtsub_file_path, x, y)
        self.part_list.append(ExtSub)
        # self.object_list.append(ExtSub)
        self.part_no += 1
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])
        
    def handle_component(self, pdm):
        connect_from = pdm.get('connect_from')
        if connect_from:
            x, y, previous_part = self.handle_split(pdm)
        else:
            x, y, previous_part = self.CheckPreviousPart()
        PDM_gtc = pdm.get('pdm', '')
        pnid_name = pdm.get('pnid_name','')
        self._require_file_path(pdm)
        valve = self.CreateGTC(pdm, previous_part, x, y)
        self.part_list.append(valve)
        self.part_no += 1
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])
        skipped_valve = ['cv', 'pc', 'ft', 'pr', 'rv', 'tk']
        valve_name =  pdm.get('pnid_name', '').lower()
        if not any(k in valve_name for k in skipped_valve):
            self.ValveSignalConnection(valve, self.Node_no, pnid_name, self.PORT)
            self.Node_no += 1
            self.PORT += 1
        
    def handle_std(self, pdm):
        connect_from = pdm.get('connect_from')
        if connect_from:
            x, y, previous_part = self.handle_split(pdm)
        else:
            x, y, previous_part = self.CheckPreviousPart()
        temp_part = self. CreateComponent(pdm, previous_part, x, y)
        self.part_list.append(temp_part)
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])
        
    def handle_straight_pipe(self, pdm):
        connect_from = pdm.get('connect_from')
        if connect_from:
            x, y, previous_part = self.handle_split(pdm)
        else:
            x, y, previous_part = self.CheckPreviousPart()
        temp_part = self.CreateStraightPipe(pdm, previous_part, x, y)
        self.part_list.append(temp_part)
        if pdm.get('connect_to') and pdm.get('connect_from'):
            self.handle_merge_split(pdm)
        else:
            self.handle_link(previous_part, self.part_list[-1])
    
    def handle_cap(self, pdm):
        x, y, previous_part = self.CheckPreviousPart()
        cap = self.doc.parts.create_part('BoundaryFlowCap','def', location_x=x, location_y=y)
        self.part_list.append(cap)
        self.handle_link(previous_part, self.part_list[-1])
        
    def handle_sensor(self, pdm):
        # The exporter writes sensor_1, sensor_2, sensor_3 ...; each has its own name.
        index = 1
        while f'sensor_{index}' in pdm:
            sensor_name = pdm.get(f'sensor_{index}')
            index += 1
            if not sensor_name:
                continue
            x, y, previous_part = self.CheckPreviousPart()
            self.AddSensor(sensor_name, self.Node_no, self.part_list[-1], self.PORT, x-self.h_space, y)
            self.Node_no += 1
            self.PORT += 1

    def save_results(self):
        """Save the generated GTSUB file"""
        file_name = self.get_user_input('Give a name to the .gtsub') + '.gtsub'
        save_path = self.choose_save_location()
        full_path = os.path.join(save_path, file_name)
        self.doc.save_as(full_path)
        print(f"File saved successfully at: {full_path}")

    def choose_save_location(self):
        """Open dialog for save location"""
        root = tk.Tk()
        root.withdraw()
        top = tk.Toplevel(root)
        top.title("Select a folder to save the file")
        directory = filedialog.askdirectory(parent=top)
        root.destroy()
        return directory

# Main execution
if __name__ == "__main__":
    # checker = PipingLibraryChecker()
    # checker.run()
    automation = PipingAutomation()
    automation.run_automation()

    


